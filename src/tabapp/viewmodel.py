"""The score as the page draws it: a plain, JSON-ready dict built from a solved score.

Every decision about what is shown (labels, which moment carries which flag,
flag titles, rounding, hints) is made here, so the page only draws. When the
sheet music is available (``NotationData`` from ``tabapp.notation``), it is merged
into the same columns: each note gets its notehead data, each column its rests,
tie continuations and signatures, and "extra" columns are added where only a
rest or a tie continuation begins (the tab draws nothing there).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Mapping

from tabsolver.instrument import Instrument
from tabsolver.pitch import pitch_letter, pitch_name
from tabsolver.render import format_beat
from tabsolver.score import Moment, Note, Score, moments
from tabsolver.solver import Flag, Solution

from tabapp.notation import NotationData

__all__ = ["FLAG_TITLES", "RANGE_HINT", "build_score_view", "format_beat"]

_NOTE_NOTATION_KEYS = ("position", "head", "stem", "stem_span", "flags", "dots", "accidental",
                       "tie_out", "grace")
_TIED_KEYS = ("position", "head", "stem", "stem_span", "flags", "dots", "tie_out")
_REST_KEYS = ("kind", "dots", "row", "whole_measure")

# Short labels shown before a flag's message. A held_note flag places the NEW note
# and lets the held one go, so it is not called "cannot be played".
FLAG_TITLES = {
    "out_of_range": "Out of range",
    "same_string": "Same string",
    "too_many_fingers": "Too many fingers",
    "too_wide": "Too wide",
    "held_note": "Held note released",
    "close_call": "Close call",
}

RANGE_HINT = ("Most notes are outside this instrument's range. "
              "Try another Octave setting or a different instrument.")


@dataclass
class _Column:
    """One column of the page: a solver moment, or an extra column (``moment`` None)."""
    order: tuple                      # sort key, see _columns
    onset: Fraction
    moment: Moment | None = None
    measure: str = ""                 # extra columns only (a real one takes its first note's)
    beat: Fraction = Fraction(1)
    rests: list[dict] = field(default_factory=list)
    tied: list[dict] = field(default_factory=list)


def build_score_view(score: Score, solution: Solution, inst: Instrument,
                     pins: Mapping[int, tuple[int, int]],
                     notation: NotationData | None = None) -> dict:
    """The score view: string labels, moments with their notes, flags, stats, hints, notation.

    ``pins`` only marks notes as pinned; ``solution`` must already honour them.
    ``notation`` (None when the sheet music could not be read) adds the notehead data
    and the extra rest/tie columns; ``moments[].index`` and ``flags[].moment`` always
    refer to the final list.
    """
    all_moments = moments(score)
    columns = _columns(all_moments, score, notation)
    position = {c.moment.index: i for i, c in enumerate(columns) if c.moment is not None}
    moment_of = {nid: position[m.index] for m in all_moments for nid in m.starting}
    flags = [_flag_view(f, moment_of) for f in solution.flags]

    # Per moment: "unplayable" beats "close_call" beats None.
    moment_flag: dict[int, str] = {}
    # Per moment: the distinct flag titles, in flag order, so a flagged column can be
    # described in words (not only by colour).
    moment_titles: dict[int, list[str]] = {}
    for f in flags:
        if moment_flag.get(f["moment"]) != "unplayable":
            moment_flag[f["moment"]] = f["kind"]
        titles = moment_titles.setdefault(f["moment"], [])
        if f["title"] not in titles:
            titles.append(f["title"])

    return {
        # A capo raises every open string, so the label is the capoed pitch.
        "string_labels": [pitch_letter(p + inst.capo) for p in inst.open_strings],
        "moments": _moment_views(columns, score, solution, pins, notation, moment_flag, moment_titles),
        "flags": flags,
        "stats": {
            "notes": len(score.notes),
            "placed": len(solution.placements),
            # An "unplayable" flag either leaves its notes unplaced or (held_note) places
            # them by releasing a held note, so the page counts these two separately.
            "unplaced": len(score.notes) - len(solution.placements),
            "released": sum(f.reason == "held_note" for f in solution.flags),
            "unplayable": sum(f.kind == "unplayable" for f in solution.flags),
            "close_calls": sum(f.kind == "close_call" for f in solution.flags),
            "cost": round(solution.total_cost, 2),
        },
        "hints": _hints(score, solution),
        "notation": None if notation is None else {"clef": dict(notation.clef),
                                                   "key_positions": {k: list(v) for k, v in
                                                                     notation.key_positions.items()}},
    }


def _columns(all_moments: list[Moment], score: Score, notation: NotationData | None) -> list[_Column]:
    """The page's columns in order: every solver moment, plus extra rest/tie columns.

    Rests and tie continuations join the (non-grace) moment that starts at their onset.
    Where no note starts, they get an extra column. Order: by onset; at one onset, an
    extra column that holds a rest comes first, then grace-note moments (in solver
    order), then the main moment, then an extra column that holds only tie
    continuations. WHY: a rest takes the beat itself while a grace note leads into what
    follows it; a tie continuation sounds with the beat the grace note leads into.
    """
    columns = []
    main_at: dict[Fraction, _Column] = {}
    for m in all_moments:
        grace = all(score.by_id(i).grace for i in m.starting)
        column = _Column(order=(m.onset, 1 if grace else 2, m.index), onset=m.onset, moment=m)
        columns.append(column)
        if not grace:
            main_at[m.onset] = column
    if notation is None:
        return columns

    extras: dict[Fraction, _Column] = {}

    def column_at(onset: Fraction, measure: str, beat: Fraction) -> _Column:
        if onset in main_at:
            return main_at[onset]
        if onset not in extras:
            extras[onset] = _Column(order=(onset, 3, 0), onset=onset, measure=measure, beat=beat)
        return extras[onset]

    for rest in notation.rests:
        column = column_at(rest["onset"], rest["measure"], rest["beat"])
        column.rests.append({k: rest[k] for k in _REST_KEYS})
        if column.moment is None:
            column.order = (column.onset, 0, 0)  # a rest starts here: before any grace moment
    for head in notation.heads:
        if not head["starts"]:
            column_at(head["onset"], head["measure"], head["beat"]).tied.append(
                {k: head[k] for k in _TIED_KEYS})
    return sorted(columns + list(extras.values()), key=lambda c: c.order)


def _moment_views(columns: list[_Column], score: Score, solution: Solution,
                  pins: Mapping[int, tuple[int, int]], notation: NotationData | None,
                  moment_flag: Mapping[int, str], moment_titles: Mapping[int, list[str]]) -> list[dict]:
    """Every column as a moment dict, numbered in order, with the measure signatures set."""
    marks = _signature_marks(columns, notation)
    heads = {} if notation is None else {h["note_id"]: h for h in notation.heads if h["starts"]}
    views = []
    for index, column in enumerate(columns):
        m = column.moment
        if m is None:
            view = {"index": index, "measure": column.measure, "beat": format_beat(column.beat),
                    "onset": float(column.onset), "flag": None, "flag_titles": [], "notes": []}
        else:
            ids = sorted(m.starting)
            first = score.by_id(ids[0])
            view = {
                "index": index,
                "measure": first.measure,
                "beat": format_beat(first.beat),
                "onset": float(m.onset),
                "flag": moment_flag.get(index),
                "flag_titles": moment_titles.get(index, []),
                "notes": [_note_view(score.by_id(i), solution, pins, heads.get(i)) for i in ids],
            }
        key, key_change, time = marks[index]
        view.update({"extra": m is None, "key": key, "key_change": key_change, "time": time,
                     "rests": column.rests, "tied": column.tied})
        views.append(view)
    return views


def _signature_marks(columns: list[_Column], notation: NotationData | None) -> list[tuple]:
    """(key, key_change, time) per column: the key in force on every column; a key change
    and a time signature only on the first column of their measure.

    A measure without any column (nothing starts in it) passes its changes on to the
    next column, so they are not lost.
    """
    if notation is None or not notation.measures:
        return [(0, False, None)] * len(columns)
    starts = [m["onset"] for m in notation.measures]
    marks = []
    seen = -1
    pending_change, pending_time = False, None
    for column in columns:
        index = 0
        for i, start in enumerate(starts):
            if start <= column.onset:
                index = i
        measure = notation.measures[index]
        if index > seen:
            for skipped in notation.measures[seen + 1:index]:
                pending_change = pending_change or skipped["key_change"]
                pending_time = skipped["time"] or pending_time
            key_change = pending_change or measure["key_change"]
            time = measure["time"] or pending_time
            pending_change, pending_time = False, None
            seen = index
            marks.append((measure["key"], key_change, time))
        else:
            marks.append((measure["key"], False, None))
    return marks


def _note_view(note: Note, solution: Solution, pins: Mapping[int, tuple[int, int]],
               head: Mapping | None = None) -> dict:
    """One note: name, timing, where it is played (or None), its alternatives and its notehead."""
    p = solution.placements.get(note.id)
    return {
        "id": note.id,
        "name": pitch_name(note.pitch),
        "duration": float(note.duration),
        "grace": note.grace,
        "placed": p is not None,
        "string": p.string if p else None,
        "fret": p.fret if p else None,
        "finger": p.finger if p else None,
        "pinned": note.id in pins,
        "alternatives": [{"string": a.string, "fret": a.fret, "extra": round(a.extra_cost, 2),
                          "current": p is not None and (a.string, a.fret) == (p.string, p.fret)}
                         for a in solution.alternatives.get(note.id, [])],
        "notation": None if head is None else {k: head[k] for k in _NOTE_NOTATION_KEYS},
    }


def _flag_view(f: Flag, moment_of: Mapping[int, int]) -> dict:
    """One flag, with its title and the index of the moment where its first note starts."""
    return {
        "kind": f.kind,
        "reason": f.reason,
        "title": FLAG_TITLES.get(f.reason, f.reason),
        "measure": f.measure,
        "beat": format_beat(f.beat),
        "note_ids": list(f.note_ids),
        "message": f.message,
        "moment": moment_of[f.note_ids[0]],
    }


def _hints(score: Score, solution: Solution) -> list[str]:
    """Advice for the whole piece; today only the "mostly out of range" hint."""
    out_of_range = {i for f in solution.flags if f.reason == "out_of_range" for i in f.note_ids}
    # Mostly out of range usually means the octave was read wrongly, not that the music is unplayable.
    if len(out_of_range) * 2 > len(score.notes):
        return [RANGE_HINT]
    return []
