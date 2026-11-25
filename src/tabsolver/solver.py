"""The solver: choose a string and fret for every note by shortest path over hand shapes.

``solve`` walks the score's moments in order. Consecutive moments that can be
played one after another form a *segment*, solved as one shortest-path problem:
each moment offers the shapes from ``shapes_for``, a shape costs ``shape_cost``,
and stepping from one shape to the next costs ``move_cost`` (infinite when a held
note would have to move). Moments that cannot be played are flagged and their
offending notes dropped; no note is ever moved or re-pitched to make things fit.

After the forward pass, a backward pass over each segment gives, for every
shape, the cheapest cost from that shape to the segment's end. Forward plus
backward is the best whole-segment cost through that shape, which yields each
note's ``Alternative`` list and its ``close_call`` flag.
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
    """The solver's answer. Unplaced notes have no entry in ``placements`` or ``alternatives``.

    ``alternatives[note_id]`` starts with the chosen placement (``extra_cost == 0.0``),
    then every other playable spot sorted by ``(extra_cost, string, fret)``.
    """
    placements: dict[int, Placement]            # placed notes only
    flags: list[Flag]                           # in moment order; unplayable before close calls
    alternatives: dict[int, list[Alternative]]  # placed notes only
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
    segments, unplayable = _solve_segments(score, inst, weights, pins, notes)

    placements: dict[int, Placement] = {}
    alternatives: dict[int, list[Alternative]] = {}
    close_calls: list[tuple[int, Flag]] = []
    total = 0.0
    for seg in segments:
        path, cost = seg.best_path()
        total += cost
        to_go = _backward(seg, weights)
        for k, (moment, shapes, i) in enumerate(zip(seg.moments, seg.shapes, path)):
            starting = set(moment.starting)
            # Held notes are in the shape too, but they keep the spot chosen where they started.
            # Placements are sorted by note id, so close calls come out in note-id order.
            for p in shapes[i].placements:
                if p.note_id in starting:
                    placements[p.note_id] = p
                    alts = _alternatives(seg, to_go, k, p, cost)
                    alternatives[p.note_id] = alts
                    if len(alts) > 1 and alts[1].extra_cost <= weights.close_call_margin:
                        close_calls.append((moment.index, _close_call(notes[p.note_id], alts)))

    # Stable sort by moment: within one moment the unplayable flags (listed first) stay first.
    flags = [f for _, f in sorted(unplayable + close_calls, key=lambda mf: mf[0])]
    return Solution(placements, flags, alternatives, total)


def _check_pins(pins: Pins | None, notes: dict[int, Note], inst: Instrument) -> None:
    """Raise ``ValueError`` for a pin on an unknown note or on a spot that cannot sound its pitch."""
    for note_id, spot in (pins or {}).items():
        if note_id not in notes:
            raise ValueError(f"pin for unknown note id {note_id}")
        if tuple(spot) not in inst.positions(notes[note_id].pitch):
            raise ValueError(f"note {note_id} cannot be played at string/fret {tuple(spot)}")


def _solve_segments(score: Score, inst: Instrument, w: Weights, pins: Pins | None,
                    notes: dict[int, Note]) -> tuple[list[_Segment], list[tuple[int, Flag]]]:
    """Forward pass: split the score into segments, fill their cost layers, collect flags.

    Each flag is returned with the index of its moment, so later flags can be merged in order.
    """
    segments: list[_Segment] = []
    flags: list[tuple[int, Flag]] = []
    dropped: set[int] = set()
    seg = _Segment()

    for m in moments(score):
        new = [notes[i] for i in m.starting]
        held = [notes[i] for i in m.sounding if i not in m.starting and i not in dropped]
        shapes = shapes_for(held + new, inst, pins)
        if shapes:
            sc = [shape_cost(s, inst, w) for s in shapes]
            if not seg.moments:
                seg = _start_segment(m, shapes, sc)
                continue
            costs, back = _step(seg.shapes[-1], seg.costs[-1], shapes, sc, w)
            if any(c < math.inf for c in costs):
                seg.append(m, shapes, sc, costs, back)
                continue
        shapes = shapes_for(new, inst, pins) if held else []
        if shapes:
            # The new notes fit on their own: let go of the held notes and start afresh.
            flags.append((m.index, _flag(
                new, "held_note", f"{_names(held)} would have to be let go to play {_names(new)}")))
            dropped.update(n.id for n in held)
            segments.append(seg)
            seg = _start_segment(m, shapes, [shape_cost(s, inst, w) for s in shapes])
        else:
            # The new notes cannot be played at all; held notes ring on undisturbed.
            reason = why_unplayable(new, inst, pins)
            named = [n for n in new if not inst.positions(n.pitch)] if reason == "out_of_range" else new
            flags.append((m.index, _flag(
                new, reason, _MESSAGES[reason].format(names=_names(named), inst=inst.name))))
            dropped.update(n.id for n in new)

    if seg.moments:
        segments.append(seg)
    return segments, flags


def _start_segment(m: Moment, shapes: list[Shape], shape_costs: list[float]) -> _Segment:
    """A new segment whose first layer is ``m``: each shape's path cost is just its own cost."""
    seg = _Segment()
    # A copy, so the path-cost layer and the shape-cost layer never alias each other.
    seg.append(m, shapes, shape_costs, list(shape_costs), [None] * len(shapes))
    return seg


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


def _backward(seg: _Segment, w: Weights) -> list[list[float]]:
    """Backward pass, the mirror of ``_step``: cheapest cost from each shape to the segment's end.

    ``to_go[k][i]`` excludes ``shapes[k][i]``'s own cost (``costs`` already includes it),
    so ``costs[k][i] + to_go[k][i]`` is the best whole-segment cost through that shape.
    """
    last = len(seg.moments) - 1
    to_go: list[list[float]] = [[] for _ in seg.moments]
    to_go[last] = [0.0] * len(seg.shapes[last])
    for k in range(last - 1, -1, -1):
        next_layer = list(zip(seg.shapes[k + 1], seg.shape_costs[k + 1], to_go[k + 1]))
        for s in seg.shapes[k]:
            best = math.inf
            for t, tc, tg in next_layer:
                c = move_cost(s, t, w) + tc + tg
                if c < best:
                    best = c
            to_go[k].append(best)
    return to_go


def _alternatives(seg: _Segment, to_go: list[list[float]], k: int, chosen: Placement,
                  segment_best: float) -> list[Alternative]:
    """Every spot the note of ``chosen`` could take at moment ``k``, chosen spot first.

    Shapes are grouped by the note's ``(string, fret)`` (fingers do not make a different
    alternative); each group's cost is its cheapest finite whole-segment total.
    """
    group_best: dict[tuple[int, int], float] = {}
    for shape, forward, backward in zip(seg.shapes[k], seg.costs[k], to_go[k]):
        total = forward + backward
        if total == math.inf:
            continue
        p = next(p for p in shape.placements if p.note_id == chosen.note_id)
        spot = (p.string, p.fret)
        if total < group_best.get(spot, math.inf):
            group_best[spot] = total

    chosen_spot = (chosen.string, chosen.fret)
    # forward + backward and the segment's best are sums in different orders, so they can differ
    # in the last bits: round away that noise, and put the chosen spot first at exactly 0.0
    # rather than trusting float luck or sort order.
    others = sorted((max(0.0, round(total - segment_best, 9)), s, f)
                    for (s, f), total in group_best.items() if (s, f) != chosen_spot)
    return [Alternative(*chosen_spot, 0.0)] + [Alternative(s, f, extra) for extra, s, f in others]


def _close_call(note: Note, alts: list[Alternative]) -> Flag:
    """A close-call flag: the chosen spot for ``note`` and its runner-up."""
    first, second = alts[0], alts[1]
    message = (f"{pitch_letter(note.pitch)} on string {first.string} fret {first.fret}; "
               f"also string {second.string} fret {second.fret} (+{second.extra_cost:.1f})")
    return Flag("close_call", "close_call", note.measure, note.beat, (note.id,), message)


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
