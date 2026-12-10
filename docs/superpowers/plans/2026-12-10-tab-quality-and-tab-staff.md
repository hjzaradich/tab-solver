# Tab Quality and Tab Staff Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make tab quality measurable against pieces with known-good tab, fix what the measurement shows (shift cost, rests, false close calls), and make MusicXML carry tab the way other programs read and write it.

**Architecture:** Part A adds a reader for the tab a file already has, a compare module with a command, and a reference folder with a pinned test; then three small changes to the solver's numbers, each judged by that test. Part B keeps the app's inner shape (a note carries its own string and fret) and handles the tab staff only at the edges: folded into the notes when a file is loaded, written out as a second staff when a file is exported.

**Tech Stack:** Python 3.10+, standard library only (`xml.etree`, `argparse`, `dataclasses`, `fractions`, `copy`). `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-10-tab-quality-and-tab-staff-design.md`

**Status:** approved by the owner on 2026-12-10. Part A (Tasks 1 to 7) and Part B (Tasks 8 to 11) can each be done without the other, except that Part B uses `read_tab` and `xml_tab` from Task 2; inside a part the order matters.

## Global Constraints

- `tabsolver` uses the standard library only and never imports `tabapp`.
- Only `src/tabsolver/musicxml.py` and `src/tabsolver/musicxml_edit.py` touch XML. Every XML change in Part B goes into `musicxml.py`; `session.py` only calls it.
- Pitches inside the library are sounding MIDI numbers; string 1 is the highest string; frets in placements, pins, tab and output are relative to the capo.
- Never drop, move or re-pitch a note to make it fit. A note that cannot be placed stays in the score.
- Output is deterministic; `tests/test_solver_oracle.py` passes after every solver change.
- A note's id is its index among the part's pitched notes in document order, after folding (Task 8). Tied notes keep the first note's id.
- Tests: no network, no real MuseScore/homr/Audiveris (except tests marked `realmusescore`), write only under `tmp_path`, `encoding="utf-8"` always, unique test file base names.
- Every module has a docstring; public functions have docstrings; non-obvious rules get a short WHY comment.
- `CLAUDE.md` has 59 lines and must stay under 60: change lines in place, add none.
- Run the whole suite before and after every task: `.venv/Scripts/python.exe -m pytest` (about 2.5 minutes; baseline on 2026-12-10: 1592 passed, 2 skipped, 3 deselected). The system Pythons have no pytest.
- Work on a branch `tab-quality` cut from `main`. One commit per task; every commit message ends with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- Each task updates the documents it makes untrue, in the same commit. `tests/test_docs.py` checks links, backticked paths and fenced commands in `README.md` and `docs/*.md`.

## Review Focus

Inputs the spec implies but does not spell out, most likely first. Each has a test in the task named.

1. **A bass note ringing under a melody that rests.** That is not silence: the hand is still holding a note, so nothing is freed. Task 5, `test_a_ringing_bass_note_keeps_the_hand`.
2. **A tab staff that is not a plain copy of the notation:** a note the notation does not have, or tab written in the middle of a bar. Removing it would drop or move a note, so the part is left exactly as it was. Task 8, `test_a_tab_note_the_notation_does_not_have_stops_the_fold` and `test_a_tab_staff_in_the_middle_of_the_bar_is_left_alone`.
3. **A tab staff whose notes carry no fret numbers, or sit in other voices.** The copies must still go, or every note is read twice. Task 8, `test_tab_staff_notes_without_numbers_are_removed_all_the_same`.
4. **Exporting a piece with a note the solver could not place, inside a chord.** The tab staff must keep its timing and must not show a fret the solver never chose. Task 10, `test_an_unplaced_chord_note_is_left_out_and_the_next_one_leads`.
5. **A project saved from a file with a tab staff, with pins.** Its note ids counted the copies; after folding they mean other notes. The pins go, with a notice, rather than land on the wrong notes. Task 8, `test_a_project_saved_with_a_tab_staff_loses_its_pins_with_a_notice`.

---

## File Structure

| File | Responsibility | Tasks |
| --- | --- | --- |
| `README.md` | Scanning paragraph; export table; what has been checked; known limitations | 1, 6, 7, 11 |
| `src/tabsolver/musicxml.py` | + `read_tab`; + folding a linked tab staff on load; + `strip_tab`; `write_tab` writes a tab staff | 2, 8, 9, 10 |
| `src/tabsolver/compare.py` (new) | Agreement between a solution and a reference tab; `python -m tabsolver.compare` | 3 |
| `tests/reference/guitar/*.musicxml` (new, 8 files) | Pieces with known-good tab | 4 |
| `tests/reference/README.md` (new) | What the folder is and how to add a piece | 4 |
| `src/tabsolver/score.py` | `Moment.rest_before` | 5 |
| `src/tabsolver/cost.py` | `Weights.rest_reset`; new defaults | 5, 6, 7 |
| `src/tabsolver/solver.py` | A rest starts a new segment | 5 |
| `src/tabsolver/cli.py` | Passes the instrument and the octave to `write_tab` | 10 |
| `src/tabapp/session.py` | Project pins after folding; the copy for MuseScore; passes the instrument and the octave to `write_tab` | 8, 9, 10 |
| `tests/helpers.py` | + `xml_tab` | 2 |
| `tests/test_musicxml_tab_read.py`, `tests/test_compare.py`, `tests/test_reference_tabs.py`, `tests/test_solver_rests.py`, `tests/test_musicxml_tab_fold.py`, `tests/test_musicxml_tab_staff.py` (new) | One file per task's subject | 2 to 10 |
| `docs/SOLVER.md`, `docs/DECISIONS.md`, `docs/OPEN-ITEMS.md`, `docs/DEVELOPMENT.md`, `docs/ARCHITECTURE.md`, `docs/API.md` | Kept true, task by task | 3 to 11 |

---

## Part A: tab quality

### Task 1: The README no longer says the app cannot edit notes

**Files:**
- Modify: `README.md` (the paragraph beginning "Scanners make mistakes." in the Scanning section)

- [ ] **Step 1: Replace the paragraph's first two sentences** with exactly:

```
Scanners make mistakes. Wrong pitches, the key and the clef are fixed in Tab Solver (see
[Fixing scanner mistakes](#fixing-scanner-mistakes)); rhythm and bar lines through
**Edit in MuseScore…**.
```

The rest of the paragraph ("Clean, straight, printed pages scan best; handwriting does not work.") stays.

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_docs.py -q`. Expected: all pass.
- [ ] **Step 3: Commit** `docs: the scanning section no longer says notes cannot be edited`

---

### Task 2: Read the tab a file already has

**Files:**
- Modify: `src/tabsolver/musicxml.py`, `tests/helpers.py`
- Test: `tests/test_musicxml_tab_read.py`

**Interfaces:**
- Produces: `read_tab(path: Path, *, part: int = 0) -> dict[int, tuple[int, int]]` in `tabsolver.musicxml`: note id → `(string, fret)` for every note whose first element carries both numbers.
- Produces: `xml_tab(note: str, string, fret) -> str` in `tests/helpers.py`: the `<note>` text with `<notations><technical><string>…</string><fret>…</fret></technical></notations>` put in before `</note>`.

- [ ] **Step 1: Add `xml_tab` to `tests/helpers.py` and write the failing tests**

```python
"""Reading the string and fret numbers a MusicXML file already carries."""
import pytest
from helpers import xml_note as n, xml_score, xml_tab
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score, read_tab, write_tab
from tabsolver.solver import solve

G = PRESETS["guitar"]


def write(tmp_path, measures):
    path = tmp_path / "tabbed.musicxml"
    path.write_text(xml_score(measures), encoding="utf-8")
    return path


def test_reads_the_string_and_fret_of_each_note(tmp_path):
    src = write(tmp_path, [xml_tab(n("C", 4), 5, 3) + n("D", 4) + xml_tab(n("E", 4), 4, 2)])
    assert read_tab(src) == {0: (5, 3), 2: (4, 2)}


def test_a_tied_note_has_one_entry_under_its_first_id(tmp_path):
    src = write(tmp_path, [xml_tab(n("C", 4, dur=4, tie="start"), 5, 3),
                           xml_tab(n("C", 4, dur=4, tie="stop"), 5, 3) + xml_tab(n("D", 4), 4, 0)])
    assert read_tab(src) == {0: (5, 3), 2: (4, 0)}


def test_half_a_tab_or_an_unreadable_number_is_no_tab(tmp_path):
    only_string = n("C", 4).replace("</note>", "<notations><technical><string>5</string></technical></notations></note>")
    src = write(tmp_path, [only_string + xml_tab(n("D", 4), 4, "x")])
    assert read_tab(src) == {}


def test_reads_back_what_write_tab_wrote(tmp_path):
    src, dst = write(tmp_path, [n("C", 4) + n("E", 4, chord=True) + n("G", 4, dur=2)]), tmp_path / "out.musicxml"
    solution = solve(read_score(src, default_octave_shift=-1), G)
    write_tab(src, dst, solution)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


def test_bad_part_index(tmp_path):
    with pytest.raises(ValueError, match="part 2 out of range"):
        read_tab(write(tmp_path, [n("C", 4)]), part=2)
```

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_musicxml_tab_read.py -q`. Expected: FAIL, `cannot import name 'read_tab'` (or `xml_tab`).
- [ ] **Step 3: Implement `read_tab` in `src/tabsolver/musicxml.py`**, next to `write_tab`. Use `_load_tree`, `_score_root`, `_select_part` and `_chains(_walk(part_el))`; a chain's id is its first note's `index`; the numbers are the first `<string>` and `<fret>` under `notations/technical` of the chain's first element, both of which must be plain non-negative integers.
- [ ] **Step 4: Run the file's tests, then the whole suite.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(musicxml): read the string and fret numbers a file already has`

---

### Task 3: Compare the solver with a reference tab

**Files:**
- Create: `src/tabsolver/compare.py`
- Modify: `tests/test_docs.py` (the `real_options` fixture), `docs/ARCHITECTURE.md` (a module row and the `tabsolver` line of the diagram)
- Test: `tests/test_compare.py`

**Interfaces:**
- Consumes: `read_tab` (Task 2).
- Produces, in `tabsolver.compare`:

```python
@dataclass(frozen=True)
class Difference:
    note_id: int
    measure: str
    beat: Fraction
    pitch: int                        # sounding MIDI
    got: tuple[int, int] | None       # the solver's (string, fret); None: not placed
    want: tuple[int, int]             # the reference's (string, fret)

@dataclass(frozen=True)
class Agreement:
    total: int                        # reference notes that exist in the score
    matched: int
    close_calls: int                  # close_call flags in the solution
    differences: tuple[Difference, ...]   # by note id

def compare(score: Score, solution: Solution, reference: Mapping[int, tuple[int, int]]) -> Agreement
def compare_file(path: Path, inst: Instrument, weights: Weights = Weights(), *, part: int = 0) -> Agreement
def format_agreement(name: str, agreement: Agreement) -> str
def main(argv: Sequence[str] | None = None) -> int      # python -m tabsolver.compare
def _parser() -> argparse.ArgumentParser
```

- `compare_file` reads the score with `default_octave_shift=inst.written_octave_shift`, solves without pins, and raises `ValueError("no string and fret numbers to compare with")` when `read_tab` is empty.
- Command: `python -m tabsolver.compare PATH... [--instrument NAME] [--weight NAME=VALUE]...`. A folder stands for the `.musicxml`, `.xml` and `.mxl` files directly inside it, by name. `--instrument` is a preset (default `guitar`), checked by hand as `cli._build_instrument` does, not with argparse `choices`, so that a wrong name returns 2 instead of raising. `--weight` sets one field of `Weights` to a float and can be repeated. Returns 0; returns 2 and prints `error: <reason>` to stderr for an unknown instrument or weight (`unknown weight 'nope'; choose from stretch, span, …`), a value that is not a number, a path that does not exist, a folder with no MusicXML files (`no MusicXML files in <folder>`), or a file that cannot be read or has no tab (`<file name>: <reason>`).

- [ ] **Step 1: Write the failing tests**

```python
"""How far the solver agrees with a tab that is known to be good."""
from fractions import Fraction

from helpers import seq, xml_note as n, xml_score, xml_tab
from tabsolver.compare import Agreement, Difference, compare, compare_file, format_agreement, main
from tabsolver.instrument import PRESETS
from tabsolver.solver import solve

G = PRESETS["guitar"]


def test_compare_counts_agreement_and_lists_what_differs():
    score = seq(60, 62, 64)                       # the solver plays 2/1, 2/3, 1/0
    solution = solve(score, G)
    result = compare(score, solution, {0: (2, 1), 1: (3, 7), 2: (1, 0), 99: (1, 1)})
    assert (result.total, result.matched) == (3, 2)        # id 99 is not in the score
    assert result.differences == (Difference(1, "1", Fraction(2), 62, (2, 3), (3, 7)),)
    assert result.close_calls == sum(f.kind == "close_call" for f in solution.flags)


def test_a_note_the_solver_could_not_place_is_a_difference():
    score = seq(100)                              # above the neck
    assert compare(score, solve(score, G), {0: (1, 20)}).differences[0].got is None


def test_a_reference_spot_the_instrument_does_not_have_is_a_difference():
    score = seq(60)
    result = compare(score, solve(score, G), {0: (9, 40)})
    assert (result.total, result.matched) == (1, 0)


def test_format_agreement():
    a = Agreement(3, 2, 1, (Difference(1, "1", Fraction(2), 62, (2, 3), (3, 7)),))
    assert format_agreement("piece.musicxml", a).splitlines() == [
        "piece.musicxml: 2 of 3 notes agree; close calls: 1",
        "  bar 1, beat 2: D4 on string 2 fret 3; the file has string 3 fret 7",
    ]
    b = Agreement(1, 0, 0, (Difference(0, "2", Fraction(5, 2), 100, None, (1, 20)),))
    assert format_agreement("x", b).splitlines()[1] == \
        "  bar 2, beat 2.5: E7 has no tab; the file has string 1 fret 20"


def piece(tmp_path, name="a_piece.musicxml"):
    """Written C4 D4 sound an octave lower on a guitar: the solver plays 5/3 and 4/0."""
    path = tmp_path / name
    path.write_text(xml_score([xml_tab(n("C", 4), 5, 3) + xml_tab(n("D", 4), 5, 5)]), encoding="utf-8")
    return path


def test_compare_file(tmp_path):
    result = compare_file(piece(tmp_path), G)
    assert (result.total, result.matched, result.differences[0].got) == (2, 1, (4, 0))


def test_main_prints_each_file_and_a_total(tmp_path, capsys):
    piece(tmp_path)
    assert main([str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("a_piece.musicxml: 1 of 2 notes agree; close calls: ")
    assert lines[1] == "  bar 1, beat 2: D3 on string 4 fret 0; the file has string 5 fret 5"
    assert lines[-1].startswith("Total: 1 of 2 notes agree (50.0%); close calls: ")


def test_main_takes_weights_and_refuses_unknown_ones(tmp_path, capsys):
    path = str(piece(tmp_path))
    assert main([path, "--weight", "shift_count=1.5", "--weight", "height=0.2"]) == 0
    assert main([path, "--weight", "nope=1"]) == 2
    assert "unknown weight 'nope'" in capsys.readouterr().err


def test_main_errors(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    plain = tmp_path / "plain.musicxml"
    plain.write_text(xml_score([n("C", 4)]), encoding="utf-8")
    assert main([str(tmp_path / "missing.musicxml")]) == 2
    assert main([str(empty)]) == 2
    assert main([str(plain)]) == 2
    assert main([str(piece(tmp_path)), "--instrument", "banjo"]) == 2
    err = capsys.readouterr().err
    assert "no MusicXML files" in err and "plain.musicxml: no string and fret numbers" in err
```

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_compare.py -q`. Expected: FAIL, no module `tabsolver.compare`.
- [ ] **Step 3: Implement `src/tabsolver/compare.py`.** Beats print through `render.format_beat`, pitches through `pitch.pitch_name`. The percentage has one decimal; a total of 0 notes prints `0.0%`. End the module with `if __name__ == "__main__": raise SystemExit(main())`, as `cli.py` does.
- [ ] **Step 4: Let the docs test know the new command.** In `tests/test_docs.py`, `real_options` also returns `"tabsolver.compare": _options(compare._parser())`. Add the `compare.py` row to `docs/ARCHITECTURE.md`. (The recipe in `docs/DEVELOPMENT.md` comes with Task 4, when the folder it names exists.)
- [ ] **Step 5: Run the file's tests, then the whole suite.** Expected: PASS.
- [ ] **Step 6: Commit** `feat(solver): compare a solution with a reference tab (python -m tabsolver.compare)`

---

### Task 4: The seed reference set and its pinned test

**Files:**
- Create: `tests/reference/guitar/` with the eight files below, `tests/reference/README.md`
- Modify: `docs/OPEN-ITEMS.md` (item 4 of "Top of the list" now reads: the reference set is small, 8 pieces and 187 notes; add pieces you know), `docs/DEVELOPMENT.md` (a recipe "Check tab quality": a fenced block with `python -m tabsolver.compare tests/reference/guitar` and `python -m tabsolver.compare tests/reference/guitar --weight shift_count=1.5`, and how to add a piece)
- Test: `tests/test_reference_tabs.py`

**Interfaces:**
- Consumes: `compare_file` (Task 3).
- Produces: `tests/reference/<preset name>/<piece>.musicxml`; `EXPECTED` in `tests/test_reference_tabs.py`, which Tasks 5 to 7 update.

**Format of every seed file:** one part; `<clef><sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change></clef>`, so the pitches in the file are the sounding pitches listed here; the `<time>` and `<divisions>` given; every pitched note carries `<notations><technical><string>S</string><fret>F</fret></technical></notations>`; the last bar is filled with rests. Entries below are `pitch string/fret`.

| File | Time, divisions | Content |
| --- | --- | --- |
| `romanza.musicxml` | 3/4, 3 | Six bars. Voice 1: three quarter notes (duration 3) on string 1. `<backup>` 9, voice 2: `E2 6/0`, duration 9. `<backup>` 9, voice 3: for each beat a rest (1), `B3 2/0` (1), `G3 3/0` (1). Voice 1 by bar: `B4 1/7, B4 1/7, B4 1/7` · `B4 1/7, A4 1/5, G4 1/3` · `G4 1/3, F#4 1/2, E4 1/0` · `E4 1/0, G4 1/3, B4 1/7` · `E5 1/12, E5 1/12, E5 1/12` · `E5 1/12, D5 1/10, C5 1/8` |
| `open_chords.musicxml` | 4/4, 1 | Ten bars, one whole-note chord each, lowest note first then `<chord/>` notes: `C3 5/3, E3 4/2, G3 3/0, C4 2/1, E4 1/0` · `G2 6/3, B2 5/2, D3 4/0, G3 3/0, B3 2/0, G4 1/3` · `D3 4/0, A3 3/2, D4 2/3, F#4 1/2` · `A2 5/0, E3 4/2, A3 3/2, C4 2/1, E4 1/0` · `E2 6/0, B2 5/2, E3 4/2, G3 3/0, B3 2/0, E4 1/0` · `E2 6/0, B2 5/2, E3 4/2, G#3 3/1, B3 2/0, E4 1/0` · `A2 5/0, E3 4/2, A3 3/2, C#4 2/2, E4 1/0` · `D3 4/0, A3 3/2, D4 2/3, F4 1/1` · `F2 6/1, C3 5/3, F3 4/3, A3 3/2, C4 2/1, F4 1/1` · `B2 5/2, D#3 4/1, A3 3/2, B3 2/0, F#4 1/2` |
| `scale_c_major.musicxml` | 4/4, 2 | Eighth notes: `C3 5/3, D3 4/0, E3 4/2, F3 4/3, G3 3/0, A3 3/2, B3 2/0, C4 2/1, D4 2/3, E4 1/0, F4 1/1, G4 1/3` |
| `scale_g_major.musicxml` | 4/4, 2 | Eighth notes: `G2 6/3, A2 5/0, B2 5/2, C3 5/3, D3 4/0, E3 4/2, F#3 4/4, G3 3/0, A3 3/2, B3 2/0, C4 2/1, D4 2/3, E4 1/0, F#4 1/2, G4 1/3` |
| `scale_e_minor_pentatonic.musicxml` | 4/4, 2 | Eighth notes: `E2 6/0, G2 6/3, A2 5/0, B2 5/2, D3 4/0, E3 4/2, G3 3/0, A3 3/2, B3 2/0, D4 2/3, E4 1/0, G4 1/3` |
| `scale_b_flat_major.musicxml` | 4/4, 2 | Eighth notes: `Bb2 5/1, C3 5/3, D3 4/0, Eb3 4/1, F3 4/3, G3 3/0, A3 3/2, Bb3 3/3, C4 2/1, D4 2/3, Eb4 2/4, F4 1/1, G4 1/3` |
| `ode_to_joy.musicxml` | 4/4, 1 | Quarter notes: `E4 1/0, E4 1/0, F4 1/1, G4 1/3` · `G4 1/3, F4 1/1, E4 1/0, D4 2/3` · `C4 2/1, C4 2/1, D4 2/3, E4 1/0` · `E4 1/0, D4 2/3, D4 2/3`, quarter rest |
| `after_rest.musicxml` | 4/4, 2 | Bar 1: eighth notes `A4 1/5, B4 1/7, C5 1/8, A4 1/5`, half rest. Bar 2: whole rest. Bar 3: half rest, eighth notes `F4 1/1, E4 1/0, D4 2/3, C4 2/1` |

- [ ] **Step 1: Write the test**

```python
"""The solver against pieces whose tab is known to be good.

Each number is pinned: a change to the solver that moves one fails here until the number
is changed on purpose. Fewer wrong notes and fewer close calls are better; say why in
the commit that changes them.
"""
from pathlib import Path

import pytest
from tabsolver.compare import compare_file
from tabsolver.instrument import PRESETS

REFERENCE = Path(__file__).parent / "reference" / "guitar"
# file: (notes, notes the solver puts elsewhere, close-call flags)
EXPECTED = {
    "after_rest.musicxml": (8, 1, 2),
    "ode_to_joy.musicxml": (15, 0, 4),
    "open_chords.musicxml": (52, 0, 0),
    "romanza.musicxml": (60, 4, 26),
    "scale_b_flat_major.musicxml": (13, 0, 2),
    "scale_c_major.musicxml": (12, 0, 7),
    "scale_e_minor_pentatonic.musicxml": (12, 0, 10),
    "scale_g_major.musicxml": (15, 0, 5),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_reference_piece(name):
    result = compare_file(REFERENCE / name, PRESETS["guitar"])
    assert (result.total, result.total - result.matched, result.close_calls) == EXPECTED[name]


def test_every_reference_file_is_pinned():
    assert {p.name for p in REFERENCE.glob("*.musicxml")} == set(EXPECTED)
```

- [ ] **Step 2: Write the eight files and `tests/reference/README.md`.** The README says: what the folder is; one sub-folder per instrument preset; how to add a piece (open it in Tab Solver, pin notes until the tab is the one you play, **Export → MusicXML**, put the file here, run `python -m tabsolver.compare tests/reference/guitar`, add its line to `EXPECTED`); and that only music free of copyright belongs here.
- [ ] **Step 3: Run** `.venv/Scripts/python.exe -m tabsolver.compare tests/reference/guitar` (with `PYTHONPATH=src` when the package is not installed). Expected last line: `Total: 182 of 187 notes agree (97.3%); close calls: 56`. The five differing notes are bar 4 of `romanza.musicxml` (G4 on string 3 fret 12, G3 on string 5 fret 10, B4 on string 2 fret 12, B3 on string 4 fret 9) and the F4 of `after_rest.musicxml` (string 2 fret 6).

The numbers in `EXPECTED` come from a prototype with the same notes. A different count of **wrong notes** means a file does not match its table: fix the file. A different count of **close calls** is pinned as printed, and the commit message says so.

- [ ] **Step 4: Run the test file, then the whole suite.** Expected: PASS.
- [ ] **Step 5: Commit** `test(solver): a reference set of pieces with known-good tab`

---

### Task 5: A rest frees the hand

**Files:**
- Modify: `src/tabsolver/score.py`, `src/tabsolver/cost.py`, `src/tabsolver/solver.py`, `tests/test_score.py`, `tests/test_solver_oracle.py`, `tests/test_reference_tabs.py`, `docs/SOLVER.md` (sections 1, 3, 4 and 7), `docs/DECISIONS.md` (a new section "Tab quality, measured (2026-12)", entry Q1)
- Test: `tests/test_solver_rests.py`

**Interfaces:**
- Produces: `Moment.rest_before: Fraction = Fraction(0)`: quarter notes of silence right before the moment (its onset minus the latest end of any earlier note, never below 0; 0 for the first moment).
- Produces: `Weights.rest_reset: float = 1.0`: silence of at least this many quarter notes starts a new segment; `math.inf` switches the rule off.

- [ ] **Step 1: Write the failing tests.** Add to `tests/test_score.py`:

```python
def test_rest_before_counts_the_silence_before_a_moment():
    score = Score.of([note(0, 60, onset=0), note(1, 62, onset=1), note(2, 64, onset=4)])
    assert [m.rest_before for m in moments(score)] == [0, 0, 2]


def test_no_rest_while_a_note_rings():
    score = Score.of([note(0, 40, onset=0, dur=8), note(1, 64, onset=0), note(2, 65, onset=4)])
    assert [m.rest_before for m in moments(score)] == [0, 0]


def test_a_grace_note_after_a_rest_takes_the_rest():
    score = Score.of([note(0, 60, onset=0), note(1, 62, onset=4, dur=0, grace=True), note(2, 64, onset=4)])
    assert [m.rest_before for m in moments(score)] == [0, 3, 0]
```

Create `tests/test_solver_rests.py`:

```python
"""A rest frees the hand: silence of rest_reset quarter notes starts a new segment."""
import math
from fractions import Fraction

from helpers import note
from tabsolver.cost import Weights
from tabsolver.instrument import PRESETS
from tabsolver.score import Score
from tabsolver.solver import solve

G = PRESETS["guitar"]
# The old shift numbers, spelled out, so that retuning the defaults does not move these tests.
OLD = Weights(shift_count=3.0, shift_dist=0.5)


def phrases(gap):
    """A4 B4 C5 A4 in eighth notes, ``gap`` quarter notes of silence, then F4 E4 D4 C4."""
    first = [note(i, p, onset=Fraction(i, 2), dur=Fraction(1, 2)) for i, p in enumerate((69, 71, 72, 69))]
    second = [note(4 + i, p, onset=2 + gap + Fraction(i, 2), dur=Fraction(1, 2))
              for i, p in enumerate((65, 64, 62, 60))]
    return first, second


def f4(gap, weights=OLD, extra=()):
    first, second = phrases(gap)
    p = solve(Score.of(first + second + list(extra)), G, weights).placements[4]
    return p.string, p.fret


def test_a_rest_frees_the_hand():
    assert f4(8) == (1, 1)


def test_without_a_rest_the_hand_stays_where_it_was():
    assert f4(0) == (2, 6)


def test_a_rest_shorter_than_rest_reset_does_not_count():
    assert f4(Fraction(1, 2)) == (2, 6)


def test_a_rest_of_exactly_rest_reset_counts():
    assert f4(1) == (1, 1)


def test_rest_reset_can_be_switched_off():
    assert f4(8, Weights(shift_count=3.0, shift_dist=0.5, rest_reset=math.inf)) == (2, 6)


def test_a_ringing_bass_note_keeps_the_hand():
    assert f4(8, extra=[note(8, 40, onset=0, dur=14)]) == (2, 6)


def test_the_cost_is_that_of_the_two_halves():
    first, second = phrases(8)
    whole = solve(Score.of(first + second), G, OLD)
    assert whole.total_cost == solve(Score.of(first), G, OLD).total_cost + solve(Score.of(second), G, OLD).total_cost
```

Add to `tests/test_solver_oracle.py` (import `dataclasses.replace`):

```python
@pytest.mark.parametrize("seed", [c[0] for c in CASES][:10])
def test_a_rest_splits_the_search_exactly(seed):
    """A score, silence, the same score again: the answer is the oracle's on each half."""
    score = random_score(seed)
    n = len(score.notes)
    later = [replace(x, id=x.id + n, onset=x.onset + 20) for x in score.notes]
    both = solve(Score.of(list(score.notes) + later), G, W)
    cost, spots = brute_force(score, G, W)
    assert both.total_cost == cost + cost
    assert {i: (p.string, p.fret) for i, p in both.placements.items()} == \
        {**spots, **{i + n: s for i, s in spots.items()}}
```

- [ ] **Step 2: Run the three files.** Expected: FAIL (`Moment` has no `rest_before`; `Weights` has no `rest_reset`; F4 at `(2, 6)`).
- [ ] **Step 3: Implement.** `moments()` keeps the latest end seen so far. In `_solve_segments`, at the top of the loop over moments, before the out-of-range step:

```python
        # A rest frees the hand: after enough silence the next notes start a new segment,
        # so getting there costs nothing. WHY here, before anything is dropped: the hand
        # was free during the rest even if this moment's own notes cannot be played.
        if seg.moments and m.rest_before >= w.rest_reset:
            segments.append(seg)
            seg = _Segment()
```

- [ ] **Step 4: Run the three files, then** `python -m tabsolver.compare tests/reference/guitar`. Expected: `after_rest.musicxml: 8 of 8 notes agree`; total `183 of 187`. In `EXPECTED`, set `after_rest.musicxml` to `(8, 0, <close calls printed>)`.
- [ ] **Step 5: Run the whole suite.** A test that fails because a piece with a rest now costs less gets its new number; a test about something else that happened to contain a rest keeps its meaning by passing `Weights(rest_reset=math.inf)`.
- [ ] **Step 6: Documents.** `docs/SOLVER.md`: `rest_before` in section 1, the `rest_reset` row in the weights table, the rule as step 0 of section 4. `docs/DECISIONS.md` Q1: the rule, the reason (finding F2 of the spec), cost to reverse (one block and one weight).
- [ ] **Step 7: Commit** `feat(solver): a rest of a quarter note or more frees the hand`

---

### Task 6: Shifting costs what it should

**Files:**
- Modify: `src/tabsolver/cost.py` (`shift_count` 3.0 → 1.0, `shift_dist` 0.5 → 0.25), `tests/test_reference_tabs.py`, the tests the new numbers move, `docs/SOLVER.md` (weights table, section 8), `docs/DECISIONS.md` (Q2), `README.md` and `docs/OPEN-ITEMS.md` (the "untuned first guesses" lines)

**Interfaces:**
- Consumes: the reference test (Task 4), the rest rule (Task 5).

- [ ] **Step 1: Save the "before" report:** `python -m tabsolver.compare tests/reference/guitar` and `python -m tabsolver.cli tests/fixtures/study.musicxml -o <temp file>`; keep both outputs for the commit message.
- [ ] **Step 2: Set the expected result first.** In `EXPECTED`, `romanza.musicxml` becomes `(60, 0, 26)`. Run the reference test. Expected: FAIL on Romanza (4 wrong notes).
- [ ] **Step 3: Change the two defaults in `Weights`.**
- [ ] **Step 4: Run** `python -m tabsolver.compare tests/reference/guitar`. Expected: `Total: 187 of 187 notes agree (100.0%)`. Pin the close-call counts it prints in `EXPECTED`. If any note still differs, stop: the prototype reached 187 with these numbers, so the cause is a reference file or Task 5, not the weights.
- [ ] **Step 5: Run the whole suite and bring it back to green.** For each failing test: one that states what the default numbers are (`tests/test_cost.py`) gets the new numbers; one that checks a rule and only happened to rely on the old ones (a tie-break, a flag's order, an alternative's extra cost) keeps its scenario by passing `Weights(shift_count=3.0, shift_dist=0.5)`. No test is deleted. The oracle tests must pass unchanged.
- [ ] **Step 6: Save the "after" report** (same two commands). The sample piece's tab is expected to be unchanged.
- [ ] **Step 7: Documents.** `docs/SOLVER.md`: new defaults; section 8 now says tuning is done against `tests/reference` with the compare command. `docs/DECISIONS.md` Q2: the numbers, the evidence (182 → 187 of 187; the seven pairs that reach 187; why 1.0/0.25 among them), cost to reverse. `README.md` known limitations and `docs/OPEN-ITEMS.md`: the weights are tuned on a small reference set, not on many players.
- [ ] **Step 8: Commit** `feat(solver): shift cost tuned on the reference set (1.0 + 0.25 per fret)`, with the before and after totals in the message body.

---

### Task 7: Close calls that mean something

**Files:**
- Modify: `src/tabsolver/cost.py` (`close_call_margin` 0.5 → 0.15), `tests/test_reference_tabs.py`, the tests the sample's lost flag moves (`tests/test_alternatives.py`, `tests/test_render.py`, `tests/test_cli.py`, `tests/app/test_viewmodel.py`, and any other the suite names), `README.md` (the command-line example block), `docs/SOLVER.md`, `docs/DECISIONS.md` (Q3), `docs/OPEN-ITEMS.md` (the screenshot line)

- [ ] **Step 1: Set the expected result first.** In `EXPECTED` the close-call numbers become: `romanza.musicxml` 4, `scale_c_major.musicxml` 1, `scale_g_major.musicxml` 1, `scale_e_minor_pentatonic.musicxml` 1, all others 0. Run the reference test. Expected: FAIL.
- [ ] **Step 2: Change the default.** Run `python -m tabsolver.compare tests/reference/guitar`. Expected: `close calls: 7` in the total. If the total is above 10, stop and report; otherwise pin what is printed.
- [ ] **Step 3: Bring the suite back to green.** The sample piece (`tests/fixtures/study.musicxml`) loses its one close call (bar 4, B on string 1 fret 7, runner-up +0.5). Tests that state what the sample shows get the new truth (one flag: the held note released). Tests whose subject is the close-call rule itself keep a close call by passing `Weights(close_call_margin=0.5)` or by using a runner-up within 0.15.
- [ ] **Step 4: Documents.** `README.md`: regenerate the command-line example from a real run (it loses its close-call line; the `!` line and the "cannot be played" line stay). `docs/SOLVER.md`: the new margin and one sentence on how it was chosen (false alarms on the reference set: 56 of 187 notes before, 7 after). `docs/DECISIONS.md` Q3. `docs/OPEN-ITEMS.md`: `docs/screenshot.png` shows a close call the sample no longer has; retake it.
- [ ] **Step 5: Run the whole suite. Commit** `feat(solver): a close call is a runner-up within 0.15, not 0.5`

---

## Part B: a tab staff other programs read

### Task 8: A linked tab staff is folded into the notes on load

**Files:**
- Modify: `src/tabsolver/musicxml.py`, `src/tabapp/session.py` (`_load_music`), `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` (a new section "A real tab staff (2026-12)", entries T1 and T2), `docs/API.md` (the project format: one sentence on pins)
- Test: `tests/test_musicxml_tab_fold.py`, two tests added to `tests/app/test_export.py`

**Interfaces:**
- Consumes: `read_tab`, `xml_tab` (Task 2).
- Produces: `_fold_tab_staves(root: Element) -> bool` in `musicxml.py`, run on every score-partwise root `_load_tree` returns, so every reader, the corrector (`musicxml_edit`) and `write_tab` see folded trees. True when any part was folded. `_load_tree` keeps its signature; a private `_load(path) -> tuple[ET.ElementTree, bool]` does the work.
- Changes: `to_plain_xml(src: Path, dst: Path) -> bool`: also returns whether a tab staff was folded.

**The rule, per part.** A part without a `TAB` clef is skipped at once. The fold either leaves every staying note exactly where it was, or does not happen.

1. A staff's clef is the first `<clef>` for its number in document order (`number` attribute, 1 when absent). The staff is a tab staff when that clef's `<sign>` is `TAB`. A note's staff is its `<staff>` text, 1 when absent.
2. Go on only when the part has at least one tab staff, at least one pitched note on another staff, and every tab staff's number is above every other staff's number. (A tab-only part is ordinary music; a tab staff above the notation is not handled.)
3. Time the part with `_walk_part`. If that raises `ValueError`, stop: the reader reports the same error when the part is read.
4. Pair every pitched note on a tab staff, in document order, with the first not yet paired note on another staff that has the same onset, written pitch and grace flag. If any tab note finds no partner, stop. WHY: then the tab staff is not a plain copy, and removing it would drop a note.
5. Remove from every measure each child (`note`, `forward`, `direction`, `harmony`, …) whose `<staff>` is a tab staff; then remove the `<backup>` elements left at the very end of the measure. In `<attributes>` remove children whose `number` is a tab staff, and set `<staves>` to the number of staves left (remove it when 1 is left).
6. Time the part again. Every staying pitched note must have the onset it had, and every measure its start and length; if not, put the part back as it was and stop. WHY: tab written in the middle of a bar holds the bar's timing together. No program is known to write that, and leaving the part alone is safe.
7. Each tab note that had both a `<string>` and a `<fret>` as plain integers gives them to its partner (`_set_tab`), unless the partner carries its own.

- [ ] **Step 1: Write the failing tests**

```python
"""A linked tab staff (notation above, the same notes again on a TAB staff) is folded away on load."""
import xml.etree.ElementTree as ET

import pytest
from helpers import xml_note as n, xml_rest, xml_score, xml_tab
from tabsolver.musicxml import read_score, read_tab, to_plain_xml

ATTRS = ('<divisions>1</divisions><staves>2</staves>'
         '<clef number="1"><sign>G</sign><line>2</line></clef>'
         '<clef number="2"><sign>TAB</sign><line>5</line></clef>'
         '<staff-details number="2"><staff-lines>6</staff-lines></staff-details>')
BACK = "<backup><duration>4</duration></backup>"


def on(staff, step, octave=4, tab=None, **kw):
    text = n(step, octave, staff=staff, **kw)
    return xml_tab(text, *tab) if tab else text


UPPER = "".join(on(1, s) for s in "EFGA")
LOWER = "".join(on(2, s, tab=(2, f), voice=5) for s, f in zip("EFGA", (5, 6, 8, 10)))


def linked(tmp_path, upper=UPPER, lower=LOWER, attrs=ATTRS, name="linked.musicxml"):
    path = tmp_path / name
    path.write_text(xml_score([upper + BACK + lower], attributes=attrs), encoding="utf-8")
    return path


def test_a_linked_tab_staff_is_not_read_as_more_notes(tmp_path):
    assert [x.pitch for x in read_score(linked(tmp_path)).notes] == [64, 65, 67, 69]


def test_the_files_own_tab_moves_onto_the_notes(tmp_path):
    assert read_tab(linked(tmp_path)) == {0: (2, 5), 1: (2, 6), 2: (2, 8), 3: (2, 10)}


def test_to_plain_xml_writes_the_folded_file_and_says_so(tmp_path):
    out = tmp_path / "plain.musicxml"
    assert to_plain_xml(linked(tmp_path), out) is True
    root = ET.parse(out).getroot()
    assert len(list(root.iter("note"))) == 4
    assert [c.findtext("sign") for c in root.iter("clef")] == ["G"]
    assert root.find(".//staves") is None and root.find(".//staff-details") is None
    assert root.find(".//backup") is None
    plain = tmp_path / "one_staff.musicxml"
    plain.write_text(xml_score([n("C", 4)]), encoding="utf-8")
    assert to_plain_xml(plain, tmp_path / "copy.musicxml") is False


def test_tab_staff_notes_without_numbers_are_removed_all_the_same(tmp_path):
    path = linked(tmp_path, lower="".join(on(2, s, voice=7) for s in "EFGA"))
    assert len(read_score(path).notes) == 4 and read_tab(path) == {}


def test_a_tab_note_the_notation_does_not_have_stops_the_fold(tmp_path):
    path = linked(tmp_path, lower="".join(on(2, s, tab=(2, 5), voice=5) for s in "EFGB"))
    assert len(read_score(path).notes) == 8                 # as before this change: nothing is dropped
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False


def test_a_tab_staff_in_the_middle_of_the_bar_is_left_alone(tmp_path):
    path = linked(tmp_path, lower=LOWER + BACK + on(1, "C", dur=4, voice=2))
    assert len(read_score(path).notes) == 9
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False


def test_chord_notes_each_find_their_own_number(tmp_path):
    upper = on(1, "C", dur=4) + on(1, "E", dur=4, chord=True)
    lower = on(2, "E", dur=4, tab=(2, 5), voice=5) + on(2, "C", dur=4, tab=(3, 5), voice=5, chord=True)
    assert read_tab(linked(tmp_path, upper, lower)) == {0: (3, 5), 1: (2, 5)}


def test_two_notes_of_one_pitch_are_paired_in_order(tmp_path):
    upper = on(1, "E", dur=4) + BACK + on(1, "E", dur=4, voice=2)
    lower = on(2, "E", dur=4, tab=(1, 0), voice=5) + BACK + on(2, "E", dur=4, tab=(2, 5), voice=6)
    path = linked(tmp_path, upper, lower)
    assert len(read_score(path).notes) == 2 and read_tab(path) == {0: (1, 0), 1: (2, 5)}


def test_a_note_with_its_own_numbers_keeps_them(tmp_path):
    path = linked(tmp_path, on(1, "E", dur=4, tab=(1, 0)), on(2, "E", dur=4, tab=(2, 5), voice=5))
    assert read_tab(path) == {0: (1, 0)}


def test_rests_and_directions_of_the_tab_staff_go_too(tmp_path):
    lower = (xml_rest(4, voice=5, staff=2)
             + "<direction><direction-type><words>let ring</words></direction-type><staff>2</staff></direction>")
    out = tmp_path / "plain.musicxml"
    assert to_plain_xml(linked(tmp_path, lower=lower), out) is True
    root = ET.parse(out).getroot()
    assert root.find(".//rest") is None and root.find(".//direction") is None


def test_a_tab_only_part_is_left_alone(tmp_path):
    attrs = "<divisions>1</divisions><clef><sign>TAB</sign><line>5</line></clef>"
    path = tmp_path / "tab_only.musicxml"
    path.write_text(xml_score(["".join(xml_tab(n(s, 4), 2, f) for s, f in zip("EFGA", (5, 6, 8, 10)))],
                              attributes=attrs), encoding="utf-8")
    assert len(read_score(path).notes) == 4 and len(read_tab(path)) == 4
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False


def test_a_tab_staff_above_the_notation_is_left_alone(tmp_path):
    attrs = ATTRS.replace('number="1"><sign>G</sign><line>2', 'number="1"><sign>TAB</sign><line>5') \
                 .replace('number="2"><sign>TAB</sign><line>5', 'number="2"><sign>G</sign><line>2')
    assert len(read_score(linked(tmp_path, attrs=attrs)).notes) == 8


def test_a_part_that_cannot_be_timed_is_left_for_the_reader_to_refuse(tmp_path):
    broken = UPPER.replace("<duration>1</duration>", "", 1)
    path = linked(tmp_path, upper=broken)
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False          # and does not raise
    with pytest.raises(ValueError, match="a note has no usable duration"):
        read_score(path)
```

Add `test_every_part_is_folded` (a two-part file, each part linked as above; `read_score(path, part=1)` has 4 notes).

Add to `tests/app/test_export.py` (it already has the `session` fixture and the imports for `ProjectData`, `save_project` and `InstrumentConfig`; `LINKED` is the linked file above as text, built with `helpers.xml_score`):

```python
PINS_GONE = "The pins of this project were cleared, because it was saved before Tab Solver read its tab staff."


def test_a_project_saved_with_a_tab_staff_loses_its_pins_with_a_notice(session, tmp_path):
    dst = tmp_path / "linked.tabproj"
    # Note 0 is the written E (sounding E3); string 4 fret 2 fits it, so only the new rule removes the pin.
    save_project(dst, ProjectData("linked.musicxml", LINKED, InstrumentConfig(), 0, {0: (4, 2)}))
    v = session.open_path(dst)
    assert v["pins"] == {} and v["notices"] == [PINS_GONE]


def test_such_a_project_without_pins_opens_without_a_notice(session, tmp_path):
    dst = tmp_path / "linked_plain.tabproj"
    save_project(dst, ProjectData("linked.musicxml", LINKED, InstrumentConfig(), 0, {}))
    assert session.open_path(dst)["notices"] == []
```

- [ ] **Step 2: Run the new tests.** Expected: FAIL (8 notes read; `to_plain_xml` returns `None`; the pin is kept).
- [ ] **Step 3: Implement the rule** in `musicxml.py`. In `Session._load_music`: `folded = to_plain_xml(path, incoming)`; when `project` is given and `folded` is true, the project's pins are not used, and if it had any the notice above is queued in place of the "Removed N pins" notice. WHY: the pins were made when the tab staff's copies counted as notes, so their ids now mean other notes.
- [ ] **Step 4: Run the new tests, then the whole suite.** Expected: PASS; no existing test changes.
- [ ] **Step 5: Documents.** `docs/DECISIONS.md` T1 (fold on load: what, why, when the part is left alone), T2 (project pins are cleared with a notice instead of being translated: such a project showed every note twice, so a kept pin is unlikely to exist, and a wrong one is worse than none). `docs/ARCHITECTURE.md`: the `musicxml.py` row. `docs/API.md`: one sentence under the project format.
- [ ] **Step 6: Commit** `fix(musicxml): a file with a linked tab staff is no longer read with every note twice`

---

### Task 9: The copy handed to MuseScore has no string or fret numbers

WHY: MuseScore draws a `<string>` on an ordinary staff as a circled number on the note and throws the `<fret>` away (finding F5 of the spec). After Task 8 a file that came with a tab staff carries those numbers on its notes in the working copy, and so does a re-opened export made by an older version. The player goes to MuseScore to fix rhythm; the page there should be clean.

**Files:**
- Modify: `src/tabsolver/musicxml.py`, `src/tabapp/session.py` (`start_external_edit`), `docs/DECISIONS.md` (T3), `docs/ARCHITECTURE.md` (the hand-off walk-through)
- Test: `tests/test_musicxml_tab_read.py`, `tests/app/test_session_external.py`

**Interfaces:**
- Produces: `strip_tab(src: Path, dst: Path) -> None` in `tabsolver.musicxml`: `src` copied to `dst` as plain XML, as `to_plain_xml` does, with `_clear_tab` applied to every `<note>`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_musicxml_tab_read.py` (add `import xml.etree.ElementTree as ET` and `strip_tab` to its imports):

```python
def test_strip_tab_removes_every_string_and_fret_and_nothing_else(tmp_path):
    slurred = xml_tab(n("C", 4), 5, 3).replace("<technical>", '<slur type="start"/><technical>')
    src, out = write(tmp_path, [slurred + xml_tab(n("D", 4), 4, 0)]), tmp_path / "stripped.musicxml"
    strip_tab(src, out)
    root = ET.parse(out).getroot()
    assert root.find(".//string") is None and root.find(".//fret") is None and root.find(".//technical") is None
    assert len(root.findall(".//slur")) == 1
    assert read_score(out) == read_score(src)
```

In `tests/app/test_session_external.py` (import `xml_note`, `xml_score`, `xml_tab` from `helpers`):

```python
def test_the_copy_for_musescore_has_no_string_or_fret_numbers(windows, tmp_path):
    src = tmp_path / "tabbed.musicxml"
    src.write_text(xml_score([xml_tab(xml_note("C", 4), 5, 3) + xml_note("D", 4)]), encoding="utf-8")
    s = make_session(work_dir=tmp_path / "work")
    try:
        s.open_path(src)
        s.start_external_edit()
        start = (tmp_path / "work" / "musescore-1" / "start.musicxml").read_text(encoding="utf-8")
        assert "<pitch>" in start and "<string>" not in start and "<fret>" not in start
    finally:
        s.close()
```

- [ ] **Step 2: Run both.** Expected: FAIL (`cannot import name 'strip_tab'`; `<string>` is in the copy).
- [ ] **Step 3: Implement `strip_tab`;** in `start_external_edit` the snapshot is made with `strip_tab(self._work_dir / _SOURCE, snapshot)` in place of `shutil.copyfile`, and the `except OSError` around it also catches `ValueError`.
- [ ] **Step 4: Run both files, then the whole suite.** Expected: PASS.
- [ ] **Step 5: Commit** `fix(musescore): the copy handed to MuseScore carries no string or fret numbers`

---

### Task 10: The export has a tab staff

**Files:**
- Modify: `src/tabsolver/musicxml.py` (`write_tab`), `src/tabsolver/cli.py` (`_run`), `src/tabapp/session.py` (`_build_export`), `tests/test_musicxml_write.py`, `tests/test_musicxml_tab_read.py`, `tests/app/test_export.py`, `tests/test_cli.py` where they call or read `write_tab`'s output, `docs/API.md` (the export table), `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` (T4 to T8)
- Test: `tests/test_musicxml_tab_staff.py`

**Interfaces:**
- Consumes: folding on load (Task 8), which is what makes an exported file read back as the same score and tab.
- Changes: `write_tab(src: Path, dst: Path, solution: Solution, inst: Instrument, *, part: int = 0, octave_shift: int | None = None) -> None`. Callers: `cli._run` passes `inst` and `octave_shift=args.octave_shift`; `Session._build_export` passes `self._inst` and `octave_shift=self._cfg.octave_shift`.
- Produces: `_declared_shift(part_el: Element) -> int | None` in `musicxml.py`: the semitones the part itself says its written pitches are shifted by (its first `<transpose>`, or 0 for a first clef with `clef-octave-change`), `None` when it says nothing. `_shift` is rewritten on top of it, with unchanged results.

**What `write_tab` writes, for the chosen part** (other parts are untouched):

0. **A part that still has a `TAB` clef once loaded** (tab only, or a shape Task 8 leaves alone) is written as today: string and fret on its own notes, no staff added. Only rule 5 below also applies to it. Rules 1 to 4 and 6 are for a part without a TAB clef.
1. No note on the existing staves carries `<string>` or `<fret>` (`_clear_tab` on every pitched note).
2. The tab staff's number `T` is the part's staff count plus one (the count is the largest `<staves>` in the part, 1 when there is none).
3. Into the first `<attributes>` of the first measure (a new one at the measure's front when it has none), each in its schema place (the order is `divisions, key, time, staves, part-symbol, instruments, clef, staff-details, transpose`): `<staves>T</staves>`; `<clef number="T"><sign>TAB</sign><line>5</line></clef>`; `<staff-details number="T">` with `<staff-lines>` = the number of strings and one `<staff-tuning line="k">` per string, line 1 the lowest string, each with `<tuning-step>`, `<tuning-alter>` (only for a sharp) and `<tuning-octave>` of the open string's pitch **plus the capo**. No `<capo>` element. WHY: frets are counted from the capo, so a tuning raised by the capo makes every fret agree with its pitch in any program.
4. In every measure, after its existing content: a `<backup>` of the distance from where the content ended to the measure's start (none when that is zero), then the measure's time-bearing elements again, in their order:
   - `<backup>`: copied as it is. `<forward>`: copied, with `<staff>T</staff>`.
   - A rest: copied.
   - A note or chord (a note and the notes with `<chord/>` after it): copies of the placed notes only, each with `<notations><technical><string>…</string><fret>…</fret></technical></notations>`. When the chord's first note is not placed, the first placed one leads: it loses `<chord/>` and takes the first note's `<duration>`, `<type>`, `<dot>`s and `<time-modification>`, so time does not shift. When none is placed: a rest of the first note's length (nothing at all for a grace note).
   - A `<note>` with neither `<pitch>` nor `<rest>` (unpitched): a rest of its length; nothing when it has `<chord/>`.
   - Every copy: `<staff>T</staff>`; its `<voice>` replaced by a number of its own (each distinct voice of the part, in order of first appearance, gets `4 * (T - 1) + 1`, `+ 2`, …; no `<voice>` counts as voice 1); without `<stem>`, `<beam>`, `<notehead>`, `<accidental>`, `<lyric>`; of its `<notations>` only `<tied>`, `<tuplet>` and the new `<technical>` stay. `<grace/>`, `<tie>`, `<type>`, `<dot>`, `<time-modification>` are kept.
5. **The part says its octave.** Let `used` be `_shift(part_el, octave_shift, inst.written_octave_shift)`, read before anything is changed. When `_declared_shift(part_el)` is not `used` (saying nothing counts as different, also when `used` is 0), every `<transpose>` of the part is removed and `<transpose><chromatic>0</chromatic><octave-change>{used // 12}</octave-change></transpose>` is put into the first `<attributes>` of the first measure. WHY: the tab's frets are for the octave the solver read. A program that reads the notes an octave away would see frets that contradict them, and this app would read its own export an octave off when the player had chosen the octave by hand. No written note changes. (`used` differs from what the part says only through the player's octave setting or the instrument's default; both are whole octaves.)
6. A measure in which an `<attributes>` with `<divisions>` follows the first `<note>` is refused: `ValueError("the time unit changes inside bar N; a tab staff cannot be added")`. The app shows it as `Could not export <name>: …`.

- [ ] **Step 1: Write the failing tests**

```python
"""The exported file: the notation staff, and below it a TAB staff with the solver's frets."""
import dataclasses
import xml.etree.ElementTree as ET

import pytest
from helpers import xml_note as n, xml_score
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score, read_tab, write_tab
from tabsolver.solver import solve

G = PRESETS["guitar"]
TRANSPOSED = "<divisions>1</divisions><transpose><chromatic>0</chromatic><octave-change>-1</octave-change></transpose>"


def export(tmp_path, measures, inst=G, attributes="<divisions>1</divisions>", octave_shift=None):
    src, dst = tmp_path / "in.musicxml", tmp_path / "out.musicxml"
    src.write_text(xml_score(measures, attributes=attributes), encoding="utf-8")
    score = read_score(src, octave_shift=octave_shift, default_octave_shift=inst.written_octave_shift)
    solution = solve(score, inst)
    write_tab(src, dst, solution, inst, octave_shift=octave_shift)
    return src, dst, ET.parse(dst).getroot(), solution


def staff(root, number):
    return [x for x in root.iter("note") if (x.findtext("staff") or "1") == str(number)]


def tab(note_el):
    return note_el.findtext("notations/technical/string"), note_el.findtext("notations/technical/fret")


def octave(root):
    return [(t.findtext("chromatic"), t.findtext("octave-change")) for t in root.iter("transpose")]


def test_the_part_gets_a_tab_staff_tuned_like_the_instrument(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("D", 4) + n("E", 4)])
    assert root.findtext(".//staves") == "2"
    assert root.find(".//clef[@number='2']").findtext("sign") == "TAB"
    details = root.find(".//staff-details[@number='2']")
    assert details.findtext("staff-lines") == "6"
    assert [(t.get("line"), t.findtext("tuning-step"), t.findtext("tuning-octave"))
            for t in details.findall("staff-tuning")] == \
        [("1", "E", "2"), ("2", "A", "2"), ("3", "D", "3"), ("4", "G", "3"), ("5", "B", "3"), ("6", "E", "4")]
    assert [c.tag for c in root.find(".//attributes")] == ["divisions", "staves", "clef", "staff-details", "transpose"]


def test_the_frets_are_on_the_tab_staff_and_nowhere_else(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("D", 4) + n("E", 4)])
    assert [tab(x) for x in staff(root, 2)] == [("5", "3"), ("4", "0"), ("4", "2")]
    assert [tab(x) for x in staff(root, 1)] == [(None, None)] * 3
    assert root.find(".//backup").findtext("duration") == "3"


def test_the_export_reads_back_as_the_same_score_and_the_same_tab(tmp_path):
    src, dst, _, solution = export(tmp_path, [n("C", 4) + n("E", 4, chord=True) + n("G", 4, dur=2)])
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


def test_two_voices_keep_their_time(tmp_path):
    bar = n("E", 5, dur=2) + n("F", 5, dur=2) + "<backup><duration>4</duration></backup>" + n("C", 4, dur=4, voice=2)
    src, dst, root, _ = export(tmp_path, [bar])
    assert [b.findtext("duration") for b in root.iter("backup")] == ["4", "4", "4"]
    assert sorted({x.findtext("voice") for x in staff(root, 2)}) == ["5", "6"]
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)


def test_an_unplaced_lone_note_is_a_rest_on_the_tab_staff(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("C", 9)])
    second = staff(root, 2)[1]
    assert second.find("rest") is not None and second.findtext("duration") == "1" and second.find("notations") is None
    assert staff(root, 1)[1].findtext("pitch/octave") == "9"            # the note itself stays


def test_an_unplaced_chord_note_is_left_out_and_the_next_one_leads(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 9, dur=2) + n("E", 4, dur=2, chord=True) + n("G", 4, dur=2)])
    lower = staff(root, 2)
    assert [x.findtext("pitch/step") for x in lower] == ["E", "G"]
    assert lower[0].find("chord") is None and lower[0].findtext("duration") == "2"


def test_a_capo_raises_the_tuning_not_the_frets(tmp_path):
    _, _, root, _ = export(tmp_path, [n("A", 4)], inst=dataclasses.replace(G, capo=2))
    lowest = root.find(".//staff-details/staff-tuning[@line='1']")
    assert (lowest.findtext("tuning-step"), lowest.findtext("tuning-alter"), lowest.findtext("tuning-octave")) == ("F", "1", "2")
    assert root.find(".//staff-details/capo") is None
    assert tab(staff(root, 2)[0]) == ("3", "0")              # the open third string under the capo


def test_the_octave_the_solver_used_is_declared(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4)])            # plain treble: read an octave down
    assert octave(root) == [("0", "-1")]


def test_an_octave_of_zero_is_written_down_too(tmp_path):
    src, dst, root, _ = export(tmp_path, [n("C", 4)], octave_shift=0)
    assert octave(root) == [("0", "0")]
    assert read_score(dst, default_octave_shift=-1) == read_score(src, octave_shift=0)


def test_a_file_that_already_says_its_octave_is_not_touched(tmp_path):
    octave_clef = ("<divisions>1</divisions><clef><sign>G</sign><line>2</line>"
                   "<clef-octave-change>-1</clef-octave-change></clef>")
    _, _, root, _ = export(tmp_path, [n("C", 3)], attributes=octave_clef)
    assert octave(root) == []
    _, _, root, _ = export(tmp_path, [n("C", 4)], attributes=TRANSPOSED)
    assert octave(root) == [("0", "-1")]


def test_an_octave_set_by_hand_replaces_what_the_file_said(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4)], attributes=TRANSPOSED, octave_shift=0)
    assert octave(root) == [("0", "0")]


def test_tied_grace_and_tuplet_notes_keep_what_makes_them_so(tmp_path):
    triplet = "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
    bar = (n("D", 4, grace=True) + n("C", 4, dur=2, tie="start") + n("C", 4, dur=2, tie="stop")
           + n("E", 4, dur=2).replace("</note>", triplet + "</note>"))
    _, _, root, _ = export(tmp_path, [bar], attributes="<divisions>2</divisions>")
    lower = staff(root, 2)
    assert lower[0].find("grace") is not None
    assert [t.get("type") for t in lower[1].findall("tie")] == ["start"] and tab(lower[1]) == tab(lower[2])
    assert lower[3].find("time-modification") is not None


def test_a_piano_part_gets_a_third_staff(tmp_path):
    attrs = ('<divisions>1</divisions><staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef>'
             '<clef number="2"><sign>F</sign><line>4</line></clef>')
    bar = n("E", 4, dur=4, staff=1) + "<backup><duration>4</duration></backup>" + n("G", 3, dur=4, voice=5, staff=2)
    _, _, root, _ = export(tmp_path, [bar], attributes=attrs)
    assert root.findtext(".//staves") == "3" and root.find(".//clef[@number='3']").findtext("sign") == "TAB"
    assert sorted(x.findtext("voice") for x in staff(root, 3)) == ["10", "9"]
    assert all(tab(x) != (None, None) for x in staff(root, 3))


def test_a_part_that_is_already_tab_keeps_its_one_staff(tmp_path):
    attrs = "<divisions>1</divisions><clef><sign>TAB</sign><line>5</line></clef>"
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("D", 4)], attributes=attrs)
    assert root.find(".//staves") is None and len(root.findall(".//clef")) == 1
    assert [tab(x) for x in root.iter("note")] == [("5", "3"), ("4", "0")]


def test_a_bass_has_four_lines(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 3)], inst=PRESETS["bass-4"])
    assert root.findtext(".//staff-details/staff-lines") == "4"


def test_a_time_unit_that_changes_inside_a_bar_is_refused(tmp_path):
    bar = n("C", 4) + "<attributes><divisions>2</divisions></attributes>" + n("D", 4, dur=2)
    with pytest.raises(ValueError, match="the time unit changes inside bar 1"):
        export(tmp_path, [bar])
```

Add `test_a_source_with_its_own_tab_staff_gets_exactly_one` (the linked file of Task 8 as the source: the output has `<staves>2</staves>` and one TAB clef) and `test_other_parts_are_untouched` (with `helpers.TWO_PART_SCORE`, `part=1`: part 1 has no `<staves>` and no TAB clef).

- [ ] **Step 2: Run the new file.** Expected: FAIL (`write_tab() takes 3 positional arguments`).
- [ ] **Step 3: Implement,** and update the two callers.
- [ ] **Step 4: Bring the older tests to the new shape.** `tests/test_musicxml_write.py`: its helper reads the tab from the tab staff's pitched notes; `test_unplaced_note_gets_no_tab_and_loses_stale_tab` now expects one tabbed note on the tab staff and none on staff 1; the three tests about where `<notations>` goes on a note (`test_existing_notations_are_kept`, `test_notations_inserted_before_lyric`, `test_tab_goes_into_the_first_of_several_notations`) become: the staff-1 note keeps its slur, fermata and lyric and gets no `<technical>`; the copy has no lyric and its only notations are the technical ones. `tests/test_musicxml_tab_read.py::test_reads_back_what_write_tab_wrote` and `tests/app/test_export.py::test_export_musicxml` (16 pitched notes with a fret each become 16 pitched notes on staff 1 without one and 16 on staff 2 with one) follow.
- [ ] **Step 5: Run the whole suite.** Expected: PASS.
- [ ] **Step 6: Documents.** `docs/API.md` export table: the MusicXML export is the score with a tab staff added below. `docs/DECISIONS.md`: T4 (one part, two staves, and why not a second part or tab only), T5 (capo in the tuning), T6 (the part says its octave, also zero), T7 (an unplaced note is left off the tab staff), T8 (a part that is already tab keeps its one staff). `docs/ARCHITECTURE.md`: `write_tab`'s description.
- [ ] **Step 7: Commit** `feat(export): the MusicXML export carries a real tab staff`

---

### Task 11: Checked with the real MuseScore, and the README says what is true

**Files:**
- Modify: `tests/app/test_musescore_real.py`, `README.md` (export table, "What has been checked", known limitations), `docs/OPEN-ITEMS.md`, `docs/DECISIONS.md` (T9), `docs/superpowers/README.md` (links to this plan and its spec)

**Interfaces:**
- Consumes: `write_tab` (Task 10), `read_tab` and folding (Tasks 2 and 8), `tabapp.musescore.convert`, `convert_command`, `find_musescore`.

- [ ] **Step 1: Add the opt-in test** (and the imports it needs: `PRESETS`, `solve`, `read_tab`, `write_tab`)

```python
@pytest.mark.realmusescore
@pytest.mark.skipif(find_musescore() is None, reason="MuseScore is not installed")
def test_real_musescore_keeps_the_tab_staff(tmp_path):
    """The exported tab goes into MuseScore and comes back with the same strings and frets."""
    guitar = PRESETS["guitar"]
    exe = find_musescore()
    solution = solve(read_score(STUDY, default_octave_shift=guitar.written_octave_shift), guitar)
    tabbed, mscz, back = tmp_path / "study.tab.musicxml", tmp_path / "study.mscz", tmp_path / "back.musicxml"
    write_tab(STUDY, tabbed, solution, guitar)
    convert(convert_command(exe, tabbed, mscz), mscz)
    convert(convert_command(exe, mscz, back), back)
    assert read_tab(back) == {i: (p.string, p.fret) for i, p in solution.placements.items()}
```

- [ ] **Step 2: Run it where MuseScore Studio 4 is installed:** `.venv/Scripts/python.exe -m pytest -m realmusescore -v`. Expected: both real tests PASS. MuseScore is **not** installed on the computer this plan was written on (2026-12-10); if it is still missing, the test is skipped: say so in the hand-over, leave the README wording of Step 3 in its "not yet checked" form, and do not claim the check.
- [ ] **Step 3: If the test passes,** open `study.tab.musicxml` in MuseScore's window once and look: a five-line staff with the notes, a six-line tab staff below with the same fret numbers Tab Solver shows. Then `README.md`: the export table's MusicXML row reads "The score with a tab staff added below it; opens in MuseScore as notation with tab"; "What has been checked" gets a row with the date and MuseScore version; Guitar Pro is named only as not checked. **If the test fails,** stop: report MuseScore's output for the first differing note and change nothing in the README beyond "not yet checked". Do not loosen the test.
- [ ] **Step 4: `docs/OPEN-ITEMS.md`:** remove what this plan settled (weights untuned); add what it leaves open: the reference set is small; Guitar Pro's reading of the export is not checked; a tab staff above the notation, or one that is not a plain copy, is not folded; a file's own tab is read but not yet offered to the player as pins; printing can now go through MuseScore's converter. `docs/superpowers/README.md`: one line each linking this plan and its spec.
- [ ] **Step 5: Run the whole suite. Commit** `test(export): the tab staff survives a round trip through the real MuseScore; docs`
