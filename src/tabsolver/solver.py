"""The solver: choose a string and fret for every note by shortest path over hand shapes.

``solve`` walks the score's moments in order. Consecutive moments that can be
played one after another form a *segment*, solved as one shortest-path problem:
each moment offers the shapes from ``shapes_for``, a shape costs ``shape_cost``,
and stepping from one shape to the next costs ``move_cost`` (infinite when a held
note would have to move). Moments that cannot be played are flagged and their
offending notes dropped; no note is ever moved or re-pitched to make things fit.

The per-segment search data (``_Segment``) is kept private so the alternatives
pass can reuse it.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from tabsolver.cost import Weights, move_cost, shape_cost
from tabsolver.instrument import Instrument
from tabsolver.pitch import pitch_letter
from tabsolver.score import Moment, Note, Score, moments
from tabsolver.shapes import Pins, Placement, Shape, shapes_for, why_unplayable


@dataclass(frozen=True)
class Flag:
    """A problem the reader should know about at one moment of the score."""
    kind: str                    # "unplayable" or "close_call"
    reason: str                  # out_of_range | same_string | too_many_fingers | too_wide | held_note | close_call
    measure: str
    beat: Fraction
    note_ids: tuple[int, ...]    # the notes starting at the flagged moment (close call: the one note)
    message: str


@dataclass(frozen=True)
class Alternative:
    """Another way to play a note, and how much more the whole solution would cost."""
    string: int
    fret: int
    extra_cost: float


@dataclass(frozen=True)
class Solution:
    """The solver's answer. Unplaced notes have no entry in ``placements``."""
    placements: dict[int, Placement]            # placed notes only
    flags: list[Flag]                           # in moment order
    alternatives: dict[int, list[Alternative]]  # filled in Task 8; {} for now
    total_cost: float


@dataclass
class _Segment:
    """One shortest-path problem: a run of moments, indexed in parallel by moment position.

    ``costs[k][i]`` is the cheapest path cost ending in ``shapes[k][i]``;
    ``back[k][i]`` is the index of the previous moment's shape on that path
    (``None`` at the first moment, or when the shape is unreachable).
    """
    moments: list[Moment] = field(default_factory=list)
    shapes: list[list[Shape]] = field(default_factory=list)
    shape_costs: list[list[float]] = field(default_factory=list)
    costs: list[list[float]] = field(default_factory=list)
    back: list[list[int | None]] = field(default_factory=list)

    def append(self, moment: Moment, shapes: list[Shape], shape_costs: list[float],
               costs: list[float], back: list[int | None]) -> None:
        """Add one moment's search layer."""
        self.moments.append(moment)
        self.shapes.append(shapes)
        self.shape_costs.append(shape_costs)
        self.costs.append(costs)
        self.back.append(back)

    def best_path(self) -> tuple[list[int], float]:
        """Return the chosen shape index per moment and the path's total cost."""
        last = self.costs[-1]
        end = _argmin(last)
        path = [end]
        for k in range(len(self.moments) - 1, 0, -1):
            path.append(self.back[k][path[-1]])
        path.reverse()
        return path, last[end]


_MESSAGES = {
    "out_of_range": "{names} is outside the range of {inst}",
    "same_string": "{names} can only be played on the same string",
    "too_many_fingers": "{names} need more than four fingers",
    "too_wide": "{names} are further apart than the hand can reach",
}


def solve(score: Score, inst: Instrument, weights: Weights = Weights(),
          pins: Pins | None = None) -> Solution:
    """Choose a placement for every playable note of ``score`` on ``inst``.

    ``pins`` forces notes onto ``(string, fret)``; an unknown note id or an
    impossible spot raises ``ValueError``. Notes that cannot be placed get a flag.
    """
    notes = {n.id: n for n in score.notes}
    _check_pins(pins, notes, inst)
    segments, flags = _solve_segments(score, inst, weights, pins, notes)

    placements: dict[int, Placement] = {}
    total = 0.0
    for seg in segments:
        path, cost = seg.best_path()
        total += cost
        for moment, shapes, i in zip(seg.moments, seg.shapes, path):
            starting = set(moment.starting)
            # Held notes are in the shape too, but they keep the spot chosen where they started.
            for p in shapes[i].placements:
                if p.note_id in starting:
                    placements[p.note_id] = p
    return Solution(placements, flags, {}, total)


def _check_pins(pins: Pins | None, notes: dict[int, Note], inst: Instrument) -> None:
    """Raise ``ValueError`` for a pin on an unknown note or on a spot that cannot sound its pitch."""
    for note_id, spot in (pins or {}).items():
        if note_id not in notes:
            raise ValueError(f"pin for unknown note id {note_id}")
        if tuple(spot) not in inst.positions(notes[note_id].pitch):
            raise ValueError(f"note {note_id} cannot be played at string/fret {tuple(spot)}")


def _solve_segments(score: Score, inst: Instrument, w: Weights, pins: Pins | None,
                    notes: dict[int, Note]) -> tuple[list[_Segment], list[Flag]]:
    """Forward pass: split the score into segments, fill their cost layers, collect flags."""
    segments: list[_Segment] = []
    flags: list[Flag] = []
    dropped: set[int] = set()
    seg = _Segment()

    for m in moments(score):
        new = [notes[i] for i in m.starting]
        held = [notes[i] for i in m.sounding if i not in m.starting and i not in dropped]
        shapes = shapes_for(held + new, inst, pins)
        if shapes:
            sc = [shape_cost(s, inst, w) for s in shapes]
            if not seg.moments:
                seg.append(m, shapes, sc, sc, [None] * len(shapes))
                continue
            costs, back = _step(seg.shapes[-1], seg.costs[-1], shapes, sc, w)
            if any(c < math.inf for c in costs):
                seg.append(m, shapes, sc, costs, back)
                continue
        shapes = shapes_for(new, inst, pins) if held else []
        if shapes:
            # The new notes fit on their own: let go of the held notes and start afresh.
            flags.append(_flag(new, "held_note",
                               f"{_names(held)} would have to be let go to play {_names(new)}"))
            dropped.update(n.id for n in held)
            segments.append(seg)
            sc = [shape_cost(s, inst, w) for s in shapes]
            seg = _Segment()
            seg.append(m, shapes, sc, sc, [None] * len(shapes))
        else:
            # The new notes cannot be played at all; held notes ring on undisturbed.
            reason = why_unplayable(new, inst, pins)
            named = [n for n in new if not inst.positions(n.pitch)] if reason == "out_of_range" else new
            flags.append(_flag(new, reason,
                               _MESSAGES[reason].format(names=_names(named), inst=inst.name)))
            dropped.update(n.id for n in new)

    if seg.moments:
        segments.append(seg)
    return segments, flags


def _step(prev_shapes: list[Shape], prev_costs: list[float], shapes: list[Shape],
          shape_costs: list[float], w: Weights) -> tuple[list[float], list[int | None]]:
    """One shortest-path layer: best cost and predecessor index for every shape."""
    costs: list[float] = []
    back: list[int | None] = []
    for s, sc in zip(shapes, shape_costs):
        best, arg = math.inf, None
        for i, (p, pc) in enumerate(zip(prev_shapes, prev_costs)):
            c = pc + move_cost(p, s, w)
            if c < best:  # strict: on a tie the earlier shape in shapes_for order wins
                best, arg = c, i
        costs.append(best + sc)
        back.append(arg)
    return costs, back


def _argmin(values: list[float]) -> int:
    """Index of the smallest value; the first one on a tie."""
    return min(range(len(values)), key=values.__getitem__)


def _flag(new: Sequence[Note], reason: str, message: str) -> Flag:
    """An unplayable flag for the moment where ``new`` starts."""
    first = min(new, key=lambda n: n.id)
    return Flag("unplayable", reason, first.measure, first.beat,
                tuple(sorted(n.id for n in new)), message)


def _names(notes: Sequence[Note]) -> str:
    """Pitch letters in note-id order, each letter once, joined by " and "."""
    letters = [pitch_letter(n.pitch) for n in sorted(notes, key=lambda n: n.id)]
    return " and ".join(dict.fromkeys(letters))
