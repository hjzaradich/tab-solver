"""The ``tab-solver`` command line: read a MusicXML score, solve it, write tab.

Responsible only for turning arguments into library calls and printing the result.
``main`` returns 0 on success and 2 for any user error (it never raises
``SystemExit`` itself), so tests and other callers can use it like a function.
"""

import argparse
import dataclasses
import sys
from pathlib import Path
from typing import Sequence

from tabsolver import instrument as instrument_mod
from tabsolver.musicxml import read_score, write_tab
from tabsolver.pitch import pitch_name
from tabsolver.render import ascii_tab, format_flags
from tabsolver.solver import solve

DEFAULT_INSTRUMENT = "guitar"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tab-solver",
        description="Choose strings and frets for a MusicXML score and write it back as tab.")
    p.add_argument("input", help="MusicXML file (.musicxml, .xml or .mxl)")
    p.add_argument("-o", "--output", help="output file (default: INPUT with suffix .tab.musicxml)")
    p.add_argument("--instrument", default=None,
                   help=f"preset name (default: {DEFAULT_INSTRUMENT}); one of "
                        + ", ".join(instrument_mod.PRESETS))
    p.add_argument("--tuning",
                   help='custom tuning, low string first, e.g. "E2 A2 D3 G3 B3 E4"; read like a '
                        "guitar (music written an octave above where it sounds; use "
                        "--octave-shift 0 for an instrument written at pitch)")
    p.add_argument("--frets", type=int, help="highest fret on the neck")
    p.add_argument("--capo", type=int, help="capo fret")
    p.add_argument("--open-reach", type=int, help="highest fret the pinky reaches without a barre")
    p.add_argument("--barre-reach", type=int, help="highest fret the pinky reaches with a barre")
    p.add_argument("--octave-shift", type=int,
                   help="octaves to add to written pitches (overrides the score and the instrument)")
    p.add_argument("--part", type=int, default=0, help="part number, counting from 0")
    p.add_argument("--pin", action="append", default=[], metavar="ID:STRING:FRET",
                   help="force note ID onto STRING and FRET (repeatable)")
    return p


def _parse_pins(texts: Sequence[str]) -> dict[int, tuple[int, int]]:
    """Turn ``ID:STRING:FRET`` texts into a pins mapping; bad text is a ValueError."""
    pins = {}
    for text in texts:
        try:
            note_id, string, fret = (int(x) for x in text.split(":"))
        except ValueError:
            raise ValueError(f"bad --pin {text!r}; expected ID:STRING:FRET with three integers") from None
        pins[note_id] = (string, fret)
    return pins


def _build_instrument(args: argparse.Namespace) -> instrument_mod.Instrument:
    """Pick the preset or custom tuning, then apply the numeric overrides."""
    overrides = {k: v for k, v in (("frets", args.frets), ("capo", args.capo),
                                   ("open_reach", args.open_reach),
                                   ("barre_reach", args.barre_reach)) if v is not None}
    if args.tuning is not None:
        if args.instrument is not None:
            raise ValueError("--tuning cannot be combined with --instrument")
        # Custom tunings are assumed to be guitar-family: written an octave above where they
        # sound, like every preset. --octave-shift 0 reads music written at pitch.
        return instrument_mod.custom(args.tuning, written_octave_shift=-1, **overrides)
    name = args.instrument or DEFAULT_INSTRUMENT
    if name not in instrument_mod.PRESETS:
        raise ValueError(f"unknown instrument {name!r}; choose from "
                         + ", ".join(instrument_mod.PRESETS))
    # replace() re-runs the Instrument checks, so bad overrides raise ValueError.
    return dataclasses.replace(instrument_mod.PRESETS[name], **overrides)


def _run(args: argparse.Namespace) -> None:
    inst = _build_instrument(args)
    pins = _parse_pins(args.pin)
    src = Path(args.input)
    dst = Path(args.output) if args.output else src.with_suffix(".tab.musicxml")
    score = read_score(src, part=args.part, octave_shift=args.octave_shift,
                       default_octave_shift=inst.written_octave_shift)
    solution = solve(score, inst, pins=pins or None)
    write_tab(src, dst, solution, inst, part=args.part, octave_shift=args.octave_shift)
    tuning = " ".join(pitch_name(p) for p in reversed(inst.open_strings))
    print(f"{inst.name}: {tuning}")
    print(ascii_tab(score, solution, inst))
    print()
    print(format_flags(solution.flags))
    print(f"Wrote {dst}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; return 0 on success, 2 on a user error."""
    args = _parser().parse_args(argv)
    try:
        _run(args)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
