# How the solver chooses strings and frets

The solver is the `tabsolver` package (`src/tabsolver/`). It uses only the Python standard
library and knows nothing about the app. Entry point:

```python
from tabsolver.solver import solve
solution = solve(score, instrument, weights=Weights(), pins={note_id: (string, fret)})
```

Conventions used everywhere below:

- Pitches are **sounding** MIDI numbers (middle C = 60). Only the MusicXML reader converts
  written pitch to sounding pitch.
- String 1 is the highest-sounding string (high E on a guitar) = index 0 of
  `Instrument.open_strings`.
- Frets in placements, pins, tab and output are **relative to the capo**. Reach and cost
  use **absolute** frets (`fret + capo`).
- Fingers: 0 open string, 1 index, 2 middle, 3 ring, 4 little finger.
- Nothing is ever moved, dropped from the score or re-pitched to make a passage fit. A note
  that cannot be placed has no tab and gets a flag.
- Results are deterministic: equal costs are broken by the sort order of `shapes_for`.

## 1. Moments

`moments(score)` in `src/tabsolver/score.py` cuts the piece at every **onset** (a time
where at least one note starts).

- One moment per distinct onset of normal notes. Each grace note gets a moment of its own,
  just before the normal moment at the same onset.
- `Moment.starting`: ids of notes that begin here. `Moment.sounding`: those plus the notes
  still ringing from earlier (a note rings while `onset + duration > moment.onset`).
- `Moment.rest_before`: quarter notes of silence right before the moment (its onset minus
  the latest end of any earlier note, never below 0; 0 for the first moment). A grace note
  after a rest takes the rest, so the chord after it sees 0.
- Tied notes were already merged into one long note by the reader, so a tie is one
  decision.

Notes still ringing are "held": the hand must keep them where they are.

## 2. Shapes and the eight validity rules

A `Shape` (`src/tabsolver/shapes.py`) is one way to finger every note sounding at a moment:
a `Placement(note_id, string, fret, finger)` per note, the hand `position` (absolute fret
under the index finger, `None` if everything is open) and `barre`.

`shapes_for(notes, inst, pins)` lists every shape that obeys all eight rules, sorted (that
order is the tie-break). Notes of equal pitch (unisons between voices) count as one note:
they share string, fret and finger.

| # | Rule | Checked in |
| --- | --- | --- |
| 1 | Each distinct pitch sits on a `(string, fret)` from `inst.positions(pitch)`. A pinned note may only use its pin. | `_candidates` |
| 2 | No two distinct pitches share a string. | `_string_assignments` |
| 3 | Fret 0 has finger 0; every other fret has a finger 1–4. | `_fingerings` |
| 4 | A higher fret takes a higher finger. | `_fingerings` |
| 5 | Two notes on the same fret with different fingers: the lower finger is on the higher-numbered string. | `_fingerings` |
| 6 | Two notes may share a finger only if it is finger 1 on the same fret: a barre. | `_fingerings` |
| 7 | Every other sounding string inside a barre's span must be fretted above the barre; an open string inside the span is invalid. | `_barre_is_clear` |
| 8 | Every pair of fretted notes with fingers `i < j` is within reach (below). | `_in_reach` |

**Reach** (`src/tabsolver/instrument.py`). `fret_x(f) = 1 - 2**(-f/12)` is the distance of
fret `f` from the nut as a fraction of the string length. The full-hand span is
`S = fret_x(reach) - fret_x(1)`, where `reach` is the instrument's `open_reach` (no barre)
or `barre_reach` (barre). Fingers `i < j` may be at most `S * (j - i + 1) / 4` apart. So
reach is measured on the real neck: the same stretch covers more frets higher up.

When there is no shape, `why_unplayable` names the first rule group that fails:
`out_of_range` (a pitch has no position), `same_string` (rules 1–2), `too_many_fingers`
(rules 3–7), else `too_wide` (rule 8).

## 3. Cost

All weights live in `Weights` in `src/tabsolver/cost.py`.

| Weight | Default | Meaning |
| --- | --- | --- |
| `stretch` | 2.0 | per fret a finger sits away from one-finger-per-fret |
| `span` | 1.0 | times the fraction of the full-hand span the shape uses |
| `barre` | 1.0 | flat cost of a barre |
| `height` | 0.1 | per fret of hand position |
| `shift_count` | 1.0 | flat cost of any change of hand position |
| `shift_dist` | 0.25 | per fret the position moves |
| `close_call_margin` | 0.15 | flag a note when its runner-up spot costs at most this much more |
| `rest_reset` | 1.0 | quarter notes of silence (with nothing ringing) that free the hand; `math.inf` switches the rule off |

**Shape cost** (`shape_cost`), with `P` = position, over the distinct fretted spots
(absolute fret `a`, finger `k`):

```
shape_cost = stretch * Σ |a - (P + k - 1)|
           + span    * (fret_x(max a) - fret_x(min a)) / S(barre)
           + barre   * (1 if barre else 0)
           + height  * P
```

A shape with nothing fretted costs 0. `P` comes from the lowest finger on its lowest fret:
`P = max(1, a - (k - 1))`.

**Move cost** (`move_cost`) from shape `A` to shape `B` at the next moment:

- infinite if a note sounding in both places differently (a held note cannot move);
- otherwise `shift_cost(A.position, B.position)`: 0 if either position is `None` (an open
  shape) or they are equal, else `shift_count + shift_dist * |ΔP|`.

The solution minimises the sum of shape costs plus move costs.

## 4. The forward pass, segments and dropped notes

`_solve_segments` in `src/tabsolver/solver.py` walks the moments in order. Consecutive
playable moments form a **segment**: one shortest-path problem whose layers are the shapes
of each moment (`_Segment.costs[k][i]` = cheapest path ending in shape `i` of moment `k`,
`back[k][i]` = its predecessor).

For each moment, with `new` = starting notes and `held` = notes still ringing (not dropped):

0. First, a rest frees the hand: if the segment has moments and `Moment.rest_before >=
   rest_reset` (default 1 quarter note; nothing can be ringing, since a ringing note ends
   the silence), the segment is closed and a new one starts, so the move across the rest
   costs nothing. This comes before anything is dropped: the hand was free during the rest
   even if this moment's own notes cannot be played.
1. Then every new note with no position on the instrument (`inst.positions(pitch)` is
   empty; a pin is always a valid spot, so pins cannot change this) is taken out: one
   `out_of_range` flag whose `note_ids` are just those notes and whose message names just
   them ("C is outside the range of guitar"), and the notes are dropped. The steps below
   continue with the remaining new notes, so a piano chord with one bass note below the
   guitar's range still gets tab for the rest. If no new note remains, the moment joins no
   segment, held notes ring on, and the segment carries on from the previous layer.
2. `shapes_for(held + new)`. If there are shapes and at least one is reachable from the
   previous layer, the moment joins the segment.
3. Otherwise, if `new` fits on its own: flag `held_note` ("F would have to be let go to
   play B"), drop the held notes from later checks, close the segment and start a new one.
   The new notes **are placed**; the held note is what gives way.
4. Otherwise the (remaining) new notes cannot be played together: flag with
   `why_unplayable`'s reason (`same_string`, `too_many_fingers` or `too_wide`; never
   `out_of_range`, step 1 took those out), leave **all** of those new notes unplaced, and
   continue the segment from the previous layer. Held notes ring on undisturbed.

`Flag.note_ids` (sorted, never empty) are the flagged notes: for `out_of_range` only the
notes outside the range (other notes of that moment may be placed); for `close_call` the
one note; for the other reasons every new note left at the moment. `render.ascii_tab` and
the app's view mark a moment by `note_ids[0]`, which always starts at that moment.

`Score.by_id(id)` is a dictionary lookup (built once in `Score.__post_init__`, left out of
equality, hashing and `repr`), because the view and the text tab call it for every note.

Each segment's best path (`best_path`, cheapest end, earliest on a tie) gives the
placements of the notes that start in it. `total_cost` is the sum over segments.

## 5. Alternatives and close calls

`_backward` computes, for each shape, the cheapest cost from it to the segment's end.
Forward + backward = the best whole-segment cost through that shape. For each placed note,
`_alternatives` groups shapes by that note's `(string, fret)` and keeps the cheapest total
per spot; `extra_cost` = that total minus the segment's best (rounded to 9 places so float
noise vanishes). The chosen spot is first with exactly 0.0, the rest sorted by
`(extra_cost, string, fret)`.

If the runner-up's `extra_cost <= close_call_margin`, the note gets a `close_call` flag:
"B on string 2 fret 0; also string 3 fret 4 (+0.1)".

The margin is 0.15 because 0.5 flagged 57 of the 187 notes of the reference set, which no
player would hesitate over (10 of the 12 notes of an open E minor pentatonic scale); at 0.15
it flags 7 (see [DECISIONS.md](DECISIONS.md), Q3).

Flags come out in moment order; within one moment the unplayable flag comes before close
calls, and close calls are in note-id order.

## 6. The grouping speed-up, and why it is exact

The plain search compares every shape with every shape of the previous moment. Chordal
pieces have hundreds of shapes per moment, so `_step` (forward) and `_backward` group
shapes instead. The result is identical to the plain search, bit for bit:

- A move from `p` to `s` is infinite unless they place the shared (held) notes identically,
  and otherwise depends only on the two positions. So previous shapes are grouped by
  `(held key, position)`, and `s` looks only at groups with its own held key.
- Forward, every member of a group costs `pc + d` with the same `d`. A group keeps only its
  **records**: walking in index order, each shape whose path cost is strictly lower than
  every earlier one. A non-record has an earlier shape at least as cheap, which wins every
  comparison and every tie (earlier index), so it can never be the answer. Sums are formed
  with the same operands in the same order as the plain loop, so they are bit-identical.
- Backward, the value is `(d + tc) + tg`, which never falls when `tc` or `tg` rises. Each
  group keeps its **Pareto front** of `(tc, tg)` pairs; no tie-break is needed because only
  the minimum is used.
- Infinite and NaN values (e.g. `Weights(shift_count=math.inf)`) are skipped exactly where
  the plain loop would never pick them, so extreme weights are tolerated.

`tests/test_solver_oracle.py` holds the plain all-pairs search and checks the solver
against it on 40 random scores, near-ties and infinite weights. Run it after any change to
`solver.py`.

Where time goes now: `shapes_for` is about 60 % of solve time. The next speed-up is to
cache its pitch-level enumeration (string assignments and fingerings depend only on the set
of pitches and the pins, not on note ids).

## 7. Known simplifications

| Simplification | Effect |
| --- | --- |
| Barres are index-finger only. | No partial barres with fingers 2–4. |
| An open string resets hand position. | Moves to and from an all-open shape cost nothing, so an open string between two distant positions hides the jump. |
| Moments are note onsets only. | Releasing a note does not create a moment; the hand is only checked where notes start. |
| Cue notes are read as ordinary notes. | They are placed and counted like any other note. |
| An illegal pin seen by `shapes_for`/`why_unplayable` is reported as `same_string`. | `solve` rejects pins on spots that cannot sound the pitch with `ValueError`, so in practice this only shows when two unison notes are pinned to different spots. |
| At a `held_note` flag the new note is placed and the held note gives way. | The flag's kind is still "unplayable"; the app titles it "Held note released". The command line and text export still say "cannot be played". |
| A pinned note's alternatives list holds only its pin. | To choose another spot, unpin first. |
| A chord that cannot be fingered leaves its whole moment unplaced. | Two notes on one string, or a stretch too wide: none of that moment's new notes get tab (an out-of-range note is the exception: only it is left out). |
| A rest frees the hand all at once. | Silence of `rest_reset` (1) quarter note or more, with nothing ringing, makes the next move free; a shorter rest changes nothing, and a longer one costs no more than a one-beat rest. |
| Weights are tuned on a small reference set, not on many players. | See below. |
| Extreme weights: `barre=inf` makes `total_cost` NaN; `shift_count=inf` with no shift-free path flags `too_wide`. | Old behaviour kept on purpose; misleading reason. |

## 8. Tuning weights

Nothing outside `tabsolver` passes weights today: the app and the command line use the
defaults in `Weights` (`src/tabsolver/cost.py`). To experiment without changing anything:

```python
from pathlib import Path
from tabsolver.cost import Weights
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score
from tabsolver.pitch import pitch_name
from tabsolver.solver import solve

inst = PRESETS["guitar"]
score = read_score(Path("piece.musicxml"), default_octave_shift=inst.written_octave_shift)
base = solve(score, inst)
trial = solve(score, inst, Weights(shift_count=1.5))
for n in score.notes:
    a, b = base.placements.get(n.id), trial.placements.get(n.id)
    if a and b and (a.string, a.fret) != (b.string, b.fret):
        print(f"bar {n.measure} beat {n.beat} {pitch_name(n.pitch)}: "
              f"{a.string}/{a.fret} -> {b.string}/{b.fret}")
print(base.total_cost, trial.total_cost)
```

The weights are tuned against the pieces in `tests/reference`, which come with a tab known to
be good: `python -m tabsolver.compare tests/reference/guitar` says how many notes the solver
puts where the file has them (187 of 187 today), and `--weight NAME=VALUE` tries another
number (zero or more; `inf` is allowed, so `rest_reset=inf` switches the rest rule off).
The set is small (8 pieces), so add pieces you know before trusting a new default.

To change a default, edit `Weights` and run `python -m pytest`. Tests that depend on the
numbers: `tests/test_cost.py` (exact shape costs), `tests/test_alternatives.py` (close-call
text and margin), `tests/test_solver.py`, `tests/test_cli.py` and
`tests/app/test_viewmodel.py` (the sample's flags). Update the expectations only when the new
tab is genuinely better, and say why in [DECISIONS.md](DECISIONS.md).

Hints: raise `shift_count` to stay in one position longer; raise `height` to prefer low
positions; raise `stretch` to avoid off-fret fingers; lower `close_call_margin` to flag fewer
notes (raise it to flag more).
