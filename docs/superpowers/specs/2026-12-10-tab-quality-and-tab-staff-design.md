# Tab quality that can be measured, and a tab staff other programs read — design

Date: 2026-12-10. Status: **approved by the owner on 2026-12-10;** built on the branch `tab-quality`.
Plan: [../plans/2026-12-10-tab-quality-and-tab-staff.md](../plans/2026-12-10-tab-quality-and-tab-staff.md).

## Why this exists

Tab Solver set out to turn sheet music into tab "the way a player would", show it, flag
the hard spots, let the player overrule any note, and save the tab for other programs.
On 2026-12-10 the whole project was reviewed against that aim: the documents, the code,
the test suite (1592 passed, 2 skipped, 140 s on this computer), the app in a browser,
and the solver run on guitar music whose fingering is not in doubt. The question was
whether there is a better way to do each part.

## What should stay as it is

| Part | Verdict | Reason |
| --- | --- | --- |
| The search (shortest path over hand shapes, held notes fixed) | Keep | It is the standard method for this problem and it is exact, fast (80 notes in 45 ms, 2000 dense notes in 1.3 s) and explainable. Learned models need a large model and training data, cannot honour pins, and are not deterministic. Open chords, barre chords and first-position scales already come out as a teacher would write them. |
| Two packages, decisions in Python, the page only draws | Keep | It is why 1592 tests can check what the player sees without a browser. |
| pywebview window over a local server | Keep | Works; replacing it buys nothing the player would notice. |
| The app's own drawing of the sheet music | Keep | A notation library would break the no-third-party-code rule and the note-above-its-fret layout. Its job is proofreading a scan, which it does. |
| homr, Audiveris and MuseScore as separate programs | Keep | Size and licences. None of the three is installed on this computer, so nothing about them was re-measured. |

The method is right. What is off is the **numbers** in the cost, that nothing **measures**
tab quality, and how the tab is **written to and read from MusicXML**.

## Findings

**F1. A famous piece comes out wrong.** Spanish Romance (Romanza), bars 1 to 6: the
melody runs along string 1 over the open B and G strings. In bar 4 the solver puts the
melody's G on string 3 fret 12 and B on string 2 fret 12, which pushes the two open
accompaniment notes to string 5 fret 10 and string 4 fret 9. Nobody plays it that way.
Cause: a change of hand position costs 3.0 + 0.5 per fret, so two easy shifts along one
string look worse than three fretted notes high on the neck.

**F2. The hand is treated as glued in place through a rest.** A phrase in fifth
position, two bars of silence, then F E D C: the F is still put on string 2 fret 6
instead of string 1 fret 1, because a shift costs the same whether there are two bars of
rest or no time at all.

**F3. Nothing measures any of this.** "Weights are untuned first guesses" is item 4 of
the to-do list. The tests check that the search is exact, not that the tab is good. On a
seed set of eight short pieces with undisputed fingering (187 notes: Romanza bars 1-6,
ten open chords, four first-position scales, Ode to Joy, the phrase after a rest) today's
solver gets 182 right; the 5 wrong notes are F1 and F2. Every note of the eight pieces,
with its length, string and fret, is in the table of the plan's Task 4.

**F4. Close calls are mostly false alarms.** On those same 187 notes, where no player
would hesitate, 56 are flagged "close call" (10 of the 12 notes of an open-position
E minor pentatonic scale). A flag that fires on 30 % of easy notes teaches the player to
ignore the Problems panel.

**F5. The MusicXML export does not open as tab in MuseScore.** The export adds
`<string>` and `<fret>` to notes on an ordinary staff. MuseScore's importer (checked in
its source, versions 4.4.4, 4.5.2, 4.6.0 and main: `MusicXmlParserNotations::addTechnical`
in `importmusicxmlpass2.cpp`) uses a fret number only when the note is on a staff whose
clef is `TAB`; on any other staff the fret is thrown away and the string number becomes
a circled number. The README says the file "opens in MuseScore, Guitar Pro and others as
tab". For MuseScore that is not true; Guitar Pro could not be checked.

**F6. A file that already has a tab staff is read with every note twice.** MuseScore,
TuxGuitar and (by report) Guitar Pro write guitar music as one part with two staves, the
notes repeated on a `TAB` staff. Tab Solver reads both copies: 4 notes become 8. The
solver copes because equal pitches share a spot, but counts, pins and corrections then
work on doubled notes, and the tab that file carries is ignored.

**F7. A stale paragraph.** The README's Scanning section still says "Tab Solver does not
edit notes"; it has corrected pitches since 2026-11-26.

## Goals

1. A reference set of pieces with known-good tab in the repository, and one command that
   says how many notes the solver agrees on and how many it flags.
2. The seed set at 187 of 187, with close-call flags on at most 10 of its notes.
3. A rest frees the hand.
4. The MusicXML export opens as notation with a tab staff below it; a file with such a
   staff opens without doubled notes, and its tab can be read.
5. The README says only what is true.

## Not goals

- Changing the search, or any new cost term beyond the rest rule (a cost for pressing a
  note instead of using an open string, remembering the hand position through an open
  string, shifts priced by note length). Each is plausible; none is needed for the seed
  set, and each should be judged by the reference set once it has more pieces.
- Weights in the app or in `tab-solver`. The compare command takes them, for tuning only.
- Printing or PDF, "play this passage in fifth position", using a file's own tab as
  pins, a faster test suite. See "Considered and not proposed".

## What would make this a failure

- Any note dropped, moved or re-pitched to make something fit.
- Output that is no longer deterministic, or a solver that no longer agrees with the
  plain all-pairs search in `tests/test_solver_oracle.py`.
- An exported file in which the tab staff and the notes disagree about a pitch.
- A pin the player set being ignored after the change, or landing on another note. (One
  narrow exception, said out loud by the app: decision 13.)

## Constraints

From `CLAUDE.md`, all still in force: `tabsolver` uses the standard library only and
never imports `tabapp`; only `musicxml.py` and `musicxml_edit.py` touch XML; pitches are
sounding MIDI numbers; string 1 is the highest; frets are relative to the capo; tests
write only under `tmp_path`, use `encoding="utf-8"` and unique file base names; every
module and public function has a docstring; `CLAUDE.md` stays under 60 lines (it has 59).

## Approaches

### Tab quality

| Approach | Trade-off |
| --- | --- |
| **A. Measure first, then change the fewest numbers the measurement asks for** (chosen) | Small, each step checked by the reference set. The seed set is small: it proves 3.0/0.5 wrong and brackets the answer (seven weight pairs reach 187 of 187) but cannot pick between them alone. |
| B. Retune by hand, as `docs/SOLVER.md` section 8 describes | No way to tell whether the next change undoes this one. |
| C. Richer cost model first (time-aware shifts, press cost, position memory) | Three new numbers to tune with nothing to tune them against. |
| D. Replace the search with a learned model | Rejected above. |

Within A, the pair **shift_count 1.0, shift_dist 0.25** is chosen from the seven that
reach 187 of 187, because its tab was also read by eye on seven runs and scales (two- and
three-octave scales, a B flat major scale, a fifth-position lick, an F sharp minor
arpeggio): it stays in position where 0.5/0.1 hops along one string (frets 2-5-9-14),
and it fixes the B flat scale and the lick that 3.0/0.5 gets oddly high on the neck.

The rest rule is the simplest exact one: silence of at least one quarter note with
nothing ringing starts a new segment, so the move across it costs nothing. A sliding
scale by note length would also touch every move in the piece; not needed yet.

### The tab staff

| Approach | Trade-off |
| --- | --- |
| **A. One part, notation staff plus a TAB staff with the notes repeated** (chosen) | What MuseScore and TuxGuitar write and what MuseScore's own import tests use. Needs each bar's notes written a second time after a `<backup>`: about 150 lines and careful tests. |
| B. Tab as a second part (a copy of the part with a TAB clef) | Simple to write, but two instruments in the other program: doubled playback, two names, not what any program expects. |
| C. Tab only (change the clef to TAB) | Simplest, but the exported file loses its notation staff. |

Inside the app nothing changes shape: a note keeps its string and fret on itself, as
today. The tab staff exists only at the edges: folded into the notes when a file is
loaded, written out when a file is exported.

## Decisions

Owner decisions are marked; the rest are the reviewer's calls, open to correction.

| # | Decision |
| --- | --- |
| 1 | Reference pieces are MusicXML files with `<string>`/`<fret>` on their notes, in `tests/reference/<preset name>/`. A piece the owner has pinned until it is right and exported from the app is a reference piece: drop it in the folder. |
| 2 | `python -m tabsolver.compare PATH...` prints, per file, notes agreeing, close calls and each differing note, then a total. `--instrument NAME`, `--weight NAME=VALUE` (repeatable). Exit 0, or 2 on an error. |
| 3 | A test pins, per reference file, the number of notes, wrong notes and close calls. Any change to the solver that moves one of them fails the test until the number is updated on purpose. |
| 4 | `Weights.rest_reset = 1.0`: silence of at least that many quarter notes before a moment, with nothing ringing, starts a new segment. `math.inf` switches it off. |
| 5 | `Weights.shift_count` 3.0 → 1.0 and `shift_dist` 0.5 → 0.25. |
| 6 | `Weights.close_call_margin` 0.5 → 0.15. Known cost: the built-in sample piece then shows no close call (its one flag, +0.5, was itself a false alarm), so the README's command-line example and `docs/screenshot.png` change. |
| 7 | On load, a linked tab staff is folded away: when a part has TAB staves numbered above its other staves, every note, rest and direction on them is removed, their clef and staff details go, and each removed note's string and fret move to its partner, the note of the same start and pitch that stays. The fold is all or nothing per part: it happens only when every tab note has a partner of its own (two notes of one pitch are paired in file order) and every staying note keeps its exact time. Otherwise the part is left as it is, as is a part with only a tab staff or with the tab staff above the notation. So no note is ever dropped or moved by it. |
| 8 | On export, the part gets one more staff with a TAB clef, the instrument's string count and tuning (each string's pitch with the capo, no `<capo>` element, so frets and pitches agree), and every placed note repeated there with its string and fret. Notes on the other staves carry no string or fret. A note that could not be placed is left off the tab staff (a rest of its length when nothing else sounds with it). A part that is already tab after loading (tab only, or one the fold left alone) gets no second tab staff: its own notes get the string and fret, as today. |
| 9 | The exported part says the octave the solver read the music in. When the part does not say it (no `<transpose>` and no octave clef) or says something else, its `<transpose>` is set to what the solver used, also when that is zero: this app reads a part that says nothing an octave down, MuseScore reads it as written. An octave the player set by hand therefore replaces what the file said. No written note changes. |
| 10 | `write_tab` takes the instrument: `write_tab(src, dst, solution, inst, *, part=0, octave_shift=None)`. |
| 11 | The claim "opens in MuseScore as tab" is made only after the opt-in test with the real MuseScore passes. MuseScore is not installed on this computer; until it is, that one check is open and the README says so. |
| 12 | The copy handed to MuseScore by **Edit in MuseScore…** carries no string or fret numbers. MuseScore would draw each as a circled number on the note (F5); after decision 7 a file that came with a tab staff has them on its notes. The tab staff such a file had is not shown in MuseScore during the edit; the player gets it back by exporting. |
| 13 | A project saved before this change from a file with a linked tab staff has pins numbered with the copies counted. They are cleared when it is opened, with the notice "The pins of this project were cleared, because it was saved before Tab Solver read its tab staff." They are not translated: such a project showed every note twice, so a kept pin is unlikely to exist, and a pin on the wrong note is worse than none. |
| Owner | Approved as proposed on 2026-12-10, with decisions 5 and 6 (the numbers), 8 (notation plus tab in one part) and 13 (old pins cleared, not translated) shown as calls to overrule; none was. MuseScore is not installed on the computer this was built on, so the check in 11 stays open. |

## The builder check

A second reader who had seen only this document and the code was asked what a builder
would still need to know. Six questions came back (2026-12-10); none needed the owner.

| Question | Settled as |
| --- | --- |
| What does export do with a part that is already tab? | Decision 8, last sentence. |
| A tab note with no partner on the notation staff; two notes of one pitch | Decision 7: the fold is all or nothing; pairs go in file order. |
| What exactly is the seed set? | The table in the plan's Task 4. |
| Do pins in old project files survive the fold? | Decision 13. |
| The file's own tab ends up on the notes that go to MuseScore | Decision 12. |
| Is an octave of zero written down? Does a forced octave replace the file's? | Decision 9: yes to both. |

## Left to the builder

Names of private helpers; the exact wording of sentences not quoted in the plan; how the
eight seed files are produced (by hand or by a throwaway script that is not committed),
as long as they match the plan's tables.

## Considered and not proposed

| Idea | Why not now |
| --- | --- |
| Print or PDF of the tab | The strongest missing feature, but a feature, not a better way of doing what exists. Two routes: the page's own print (needs a print layout) or MuseScore's converter once the export has a tab staff (free after this work, and engraved with beams and slurs). Worth its own decision afterwards. |
| "Play this passage in fifth position" | A real need (pinning twelve notes one by one is the only way today), but new interface and a new kind of pin. |
| Use a file's own tab as pins | Becomes a few lines once `read_tab` exists; needs a decision on how the app asks. |
| Cache `shapes_for` | Solving is already fast enough that a pin click on an 80-note piece takes 45 ms. |
| Tests in parallel | No single slow test (the top 40 take 60 of 140 s); a parallel runner would be a new development dependency and could not be tried here. |
| Split `session.py` (1503 lines) and `app.js` (1571 lines) | Tidiness only. |
| Compare the two scanners' readings | Needs real pages and both programs; neither is installed here. |
