"""How far the solver agrees with a tab that is known to be good.

Reads the string and fret numbers a MusicXML file already carries, solves the same notes
without them, and counts the notes where the two agree. ``python -m tabsolver.compare PATH...``
prints the result for each file. Library code is pure; only ``compare_file`` and ``main`` read files.
"""
from __future__ import annotations

import argparse
import dataclasses
import math
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Mapping, Sequence

from tabsolver import instrument as instrument_mod
from tabsolver.cost import Weights
from tabsolver.instrument import Instrument
from tabsolver.musicxml import read_score, read_tab
from tabsolver.pitch import pitch_name
from tabsolver.render import format_beat
from tabsolver.score import Score
from tabsolver.solver import Solution, solve

DEFAULT_INSTRUMENT = "guitar"
_SUFFIXES = (".musicxml", ".xml", ".mxl")


@dataclass(frozen=True)
class Difference:
    """One note where the solver's spot is not the reference's."""
    note_id: int
    measure: str
    beat: Fraction
    pitch: int                        # sounding MIDI
    got: tuple[int, int] | None       # the solver's (string, fret); None: not placed
    want: tuple[int, int]             # the reference's (string, fret)


@dataclass(frozen=True)
class Agreement:
    """The result of comparing one solution with one reference."""
    total: int                        # reference notes that exist in the score
    matched: int
    close_calls: int                  # close_call flags in the solution
    differences: tuple[Difference, ...]   # by note id


def compare(score: Score, solution: Solution, reference: Mapping[int, tuple[int, int]]) -> Agreement:
    """Count the notes where the solution puts a note on the reference's string and fret.

    Reference ids that are not in the score are left out. A spot the instrument does not
    have is simply a difference: the reference is not checked against the instrument.
    """
    ids = {note.id for note in score.notes}
    total = matched = 0
    differences = []
    for note_id in sorted(reference):
        if note_id not in ids:
            continue
        total += 1
        want = tuple(reference[note_id])
        placement = solution.placements.get(note_id)
        got = (placement.string, placement.fret) if placement else None
        if got == want:
            matched += 1
            continue
        note = score.by_id(note_id)
        differences.append(Difference(note_id, note.measure, note.beat, note.pitch, got, want))
    close_calls = sum(f.kind == "close_call" for f in solution.flags)
    return Agreement(total, matched, close_calls, tuple(differences))


def compare_file(path: Path, inst: Instrument, weights: Weights = Weights(), *, part: int = 0) -> Agreement:
    """Solve the file's notes without its tab and compare with the tab it carries."""
    reference = read_tab(path, part=part)
    if not reference:
        raise ValueError("no string and fret numbers to compare with")
    score = read_score(path, part=part, default_octave_shift=inst.written_octave_shift)
    return compare(score, solve(score, inst, weights), reference)


def format_agreement(name: str, agreement: Agreement) -> str:
    """A heading line, then one line for each difference."""
    lines = [f"{name}: {agreement.matched} of {agreement.total} notes agree; "
             f"close calls: {agreement.close_calls}"]
    for d in agreement.differences:
        spot = "has no tab" if d.got is None else f"on string {d.got[0]} fret {d.got[1]}"
        lines.append(f"  bar {d.measure}, beat {format_beat(d.beat)}: {pitch_name(d.pitch)} {spot}; "
                     f"the file has string {d.want[0]} fret {d.want[1]}")
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m tabsolver.compare",
        description="Compare the solver's tab with the string and fret numbers a MusicXML file already has.")
    p.add_argument("paths", nargs="+", metavar="PATH",
                   help="a MusicXML file, or a folder of them (.musicxml, .xml, .mxl)")
    p.add_argument("--instrument", default=DEFAULT_INSTRUMENT,
                   help=f"preset name (default: {DEFAULT_INSTRUMENT}); one of "
                        + ", ".join(instrument_mod.PRESETS))
    p.add_argument("--weight", action="append", default=[], metavar="NAME=VALUE",
                   help="set one cost weight, e.g. shift_count=1.5 (repeatable)")
    return p


def _build_weights(texts: Sequence[str]) -> Weights:
    """Apply ``NAME=VALUE`` texts to the default weights; bad text is a ValueError."""
    names = [f.name for f in dataclasses.fields(Weights)]
    values = {}
    for text in texts:
        name, _, number = text.partition("=")
        if name not in names:
            raise ValueError(f"unknown weight {name!r}; choose from " + ", ".join(names))
        try:
            value = float(number)
        except ValueError:
            value = math.nan
        # WHY: NaN makes every cost comparison false, so the search goes quietly wrong; a
        # negative weight rewards what it should punish. inf stays: rest_reset=inf is the
        # way to switch the rest rule off.
        if math.isnan(value) or value < 0:
            raise ValueError(f"bad --weight {text!r}; expected NAME=NUMBER, zero or more")
        values[name] = value
    return dataclasses.replace(Weights(), **values)


def _files(paths: Sequence[str]) -> list[Path]:
    """Expand each folder into its MusicXML files, by name; a file stands for itself."""
    files = []
    for text in paths:
        path = Path(text)
        if path.is_dir():
            found = sorted((f for f in path.iterdir()
                            if f.is_file() and f.suffix.lower() in _SUFFIXES), key=lambda f: f.name)
            if not found:
                raise ValueError(f"no MusicXML files in {path}")
            files.extend(found)
        elif path.exists():
            files.append(path)
        else:
            raise ValueError(f"no such file or folder: {path}")
    return files


def _run(args: argparse.Namespace) -> None:
    # Checked by hand, not with argparse choices, so that a wrong name returns 2.
    if args.instrument not in instrument_mod.PRESETS:
        raise ValueError(f"unknown instrument {args.instrument!r}; choose from "
                         + ", ".join(instrument_mod.PRESETS))
    inst = instrument_mod.PRESETS[args.instrument]
    weights = _build_weights(args.weight)
    files = _files(args.paths)
    total = matched = close_calls = 0
    for path in files:
        try:
            result = compare_file(path, inst, weights)
        except (ValueError, OSError) as e:
            raise ValueError(f"{path.name}: {e}") from None
        print(format_agreement(path.name, result))
        total += result.total
        matched += result.matched
        close_calls += result.close_calls
    percent = 100.0 * matched / total if total else 0.0
    print(f"Total: {matched} of {total} notes agree ({percent:.1f}%); close calls: {close_calls}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; return 0 on success, 2 on a user error."""
    args = _parser().parse_args(argv)
    try:
        _run(args)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
