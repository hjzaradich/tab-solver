"""The score as the page draws it: a plain, JSON-ready dict built from a solved score.

Every decision about what is shown (labels, which moment carries which flag,
flag titles, rounding, hints) is made here, so the page only draws. When the
sheet music is available, it arrives already laid out (``NotationLayout`` from
``tabapp.notation``, built once per document): this module only joins it with the
solver's result, so each note gets its notehead data, each column its rests, tie
continuations and signatures, and the "extra" columns (where only a rest or a tie
continuation begins; the tab draws nothing there) take their place in the list.
For a scanned piece the bars that do not add up to their time signature
(``tabapp.barcheck``) are marked on their columns and named in the hints.
"""

from __future__ import annotations

from typing import Mapping

from tabsolver.instrument import Instrument
from tabsolver.pitch import pitch_letter, pitch_name
from tabsolver.render import format_beat
from tabsolver.score import Moment, Note, Score, moments
from tabsolver.solver import Flag, Solution

from tabapp.barcheck import UnevenBar, bar_hints
from tabapp.notation import NotationLayout

__all__ = ["FLAG_TITLES", "RANGE_HINT", "build_score_view", "format_beat"]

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

_NO_NOTATION = {"extra": False, "key": 0, "key_change": False, "time": None}


def build_score_view(score: Score, solution: Solution, inst: Instrument,
                     pins: Mapping[int, tuple[int, int]],
                     notation: NotationLayout | None = None, *,
                     uneven_bars: Mapping[str, UnevenBar] | None = None) -> dict:
    """The score view: string labels, moments with their notes, flags, stats, hints, notation.

    ``pins`` only marks notes as pinned; ``solution`` must already honour them.
    ``notation`` (None when the sheet music could not be read) is the layout built for
    this score; ``moments[].index`` and ``flags[].moment`` always refer to the final
    list. A layout built for a different score raises ``ValueError``.
    ``uneven_bars`` (``barcheck.uneven_bars``; None or empty: nothing to say) puts each
    marked bar's sentence on its columns (``moments[].bar_check``) and adds
    ``barcheck.bar_hints`` to the hints.
    """
    all_moments = moments(score)
    if notation is None:
        columns: tuple = tuple((m.index, None) for m in all_moments)
    else:
        if notation.moment_ids != tuple(m.starting for m in all_moments):
            raise ValueError("the sheet music was laid out for another score")
        columns = notation.columns
    position = {index: i for i, (index, _) in enumerate(columns) if index is not None}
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

    heads = notation.notes if notation is not None else {}
    views = []
    for i, (index, extras) in enumerate(columns):
        if index is None:
            view = {"index": i, "measure": extras["measure"], "beat": extras["beat"],
                    "onset": extras["onset"], "flag": None, "flag_titles": [], "notes": []}
        else:
            view = _moment_view(all_moments[index], i, score, solution, pins, heads,
                                moment_flag.get(i), moment_titles.get(i, []))
        if extras is None:
            view.update(_NO_NOTATION, rests=[], tied=[])
        else:
            view.update(extra=extras["extra"], key=extras["key"], key_change=extras["key_change"],
                        time=extras["time"], rests=extras["rests"], tied=extras["tied"])
        # A bar where probably only a rest was not read is named in the hints, not marked.
        bar = (uneven_bars or {}).get(view["measure"])
        view["bar_check"] = bar.message if bar is not None and not bar.rest_only else None
        views.append(view)

    return {
        # A capo raises every open string, so the label is the capoed pitch.
        "string_labels": [pitch_letter(p + inst.capo) for p in inst.open_strings],
        "moments": views,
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
        "hints": _hints(score, solution) + bar_hints(uneven_bars or {}),
        "notation": None if notation is None else notation.notation,
    }


def _moment_view(m: Moment, index: int, score: Score, solution: Solution,
                 pins: Mapping[int, tuple[int, int]], heads: Mapping[int, dict],
                 flag: str | None, flag_titles: list[str]) -> dict:
    """One moment: where it is, its flag and flag titles, and the notes that start there (by id)."""
    ids = sorted(m.starting)
    first = score.by_id(ids[0])
    return {
        "index": index,
        "measure": first.measure,
        "beat": format_beat(first.beat),
        "onset": float(m.onset),
        "flag": flag,
        "flag_titles": flag_titles,
        "notes": [_note_view(score.by_id(i), solution, pins, heads.get(i)) for i in ids],
    }


def _note_view(note: Note, solution: Solution, pins: Mapping[int, tuple[int, int]],
               head: dict | None = None) -> dict:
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
        "notation": head,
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
