"""Text outputs: ASCII tablature and the human-readable flag report.

Responsible only for turning a Score + Solution into strings. No file I/O.
"""
from __future__ import annotations

from fractions import Fraction
from typing import Sequence

from .instrument import Instrument
from .pitch import pitch_letter
from .score import Score, moments
from .solver import Flag, Solution

_CELL = 3
_KIND_TEXT = {"unplayable": "cannot be played", "close_call": "close call"}


def format_beat(beat: Fraction) -> str:
    """Whole beats print as integers; others as a decimal of at most 3 places ("2.5", "1.333")."""
    if beat.denominator == 1:
        return str(beat.numerator)
    return f"{float(beat):.3f}".rstrip("0").rstrip(".")


def format_flags(flags: Sequence[Flag]) -> str:
    """One line per flag: ``bar M, beat B: <kind text>: <message>``; ``No flags.`` when empty."""
    if not flags:
        return "No flags."
    return "\n".join(f"bar {f.measure}, beat {format_beat(f.beat)}: "
                     f"{_KIND_TEXT.get(f.kind, f.kind)}: {f.message}" for f in flags)


def ascii_tab(score: Score, solution: Solution, inst: Instrument, width: int = 78) -> str:
    """Render the solution as ASCII tab, string 1 on top, wrapping at measure boundaries.

    Each moment is a 3-character cell holding the frets of the notes that START there.
    A moment with an unplayable flag gets a ``!`` on an extra line under the strings.
    A single measure longer than ``width`` stays on one over-long line (never split).
    """
    labels = [pitch_letter(p + inst.capo) for p in inst.open_strings]
    label_w = max(len(s) for s in labels)
    labels = [s.ljust(label_w) for s in labels]   # pad so the columns stay aligned
    unplayable = {f.note_ids[0] for f in solution.flags if f.kind == "unplayable" and f.note_ids}
    n_strings = len(labels)

    # Each measure is (one string of cells per instrument string, "!" line cells).
    measures: list[tuple[list[str], str]] = []
    current: str | None = None
    rows: list[str] = []
    bangs = ""
    for m in moments(score):
        measure = score.by_id(min(m.starting)).measure
        if measure != current:
            if current is not None:
                measures.append((rows, bangs))
            rows, bangs, current = [""] * n_strings, "", measure
        cells = [""] * n_strings
        for nid in m.starting:
            p = solution.placements.get(nid)
            if p is not None:
                cells[p.string - 1] = str(p.fret)   # unisons share string+fret: one number
        rows = [r + c.ljust(_CELL, "-") for r, c in zip(rows, cells)]
        bangs += "!".ljust(_CELL) if unplayable & set(m.starting) else " " * _CELL
    if current is not None:
        measures.append((rows, bangs))

    indent = " " * (label_w + 1)
    blocks: list[list[tuple[list[str], str]]] = []
    size = 0
    for measure_rows, measure_bangs in measures:
        length = len(measure_rows[0]) + 1          # cells plus the closing "|"
        if blocks and len(indent) + size + length <= width:
            blocks[-1].append((measure_rows, measure_bangs))
            size += length
        else:
            blocks.append([(measure_rows, measure_bangs)])
            size = length
    if not blocks:
        blocks = [[]]

    out: list[str] = []
    for block in blocks:
        lines = [f"{labels[i]}|" + "".join(r[i] + "|" for r, _ in block) for i in range(n_strings)]
        bang_line = (indent + "".join(b + " " for _, b in block)).rstrip()
        if "!" in bang_line:
            lines.append(bang_line)
        out.append("\n".join(lines))
    return "\n\n".join(out)
