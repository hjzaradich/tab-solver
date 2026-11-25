"""Hand shapes: every way to finger one moment's notes on an instrument.

A ``Shape`` places each note on a ``(string, fret)`` with a finger. ``shapes_for``
enumerates all valid shapes for a set of simultaneous notes; ``why_unplayable``
explains why there are none. Validity is checked in three stages that
``why_unplayable`` can ask about separately:

* strings (rules 1-2): ``_string_assignments``
* fingers (rules 3-7): ``_fingerings``
* reach   (rule 8):    ``_in_reach``

Notes of equal pitch count as one note: they share string, fret and finger.
Frets in a ``Placement`` are relative to the capo; reach uses absolute frets.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

from tabsolver.instrument import Instrument, within_reach
from tabsolver.score import Note

Pins = Mapping[int, tuple[int, int]]  # note_id -> (string, fret)

_Spot = tuple[int, int]               # (string, fret), fret relative to the capo
_Assignment = dict[int, _Spot]        # pitch -> spot
_Fingers = dict[int, int]             # pitch -> finger


@dataclass(frozen=True, order=True)
class Placement:
    """Where one note is played: string, capo-relative fret, and finger (0 = open)."""
    note_id: int
    string: int
    fret: int       # relative to the capo
    finger: int     # 0 open, 1-4 fretted


@dataclass(frozen=True, order=True)
class Shape:
    """One playable fingering of a moment: one ``Placement`` per note, sorted by note id.

    ``position`` is the absolute fret under the index finger (``None`` when every
    note is open); ``barre`` is true when finger 1 holds more than one string.
    """
    placements: tuple[Placement, ...]   # one per note, sorted by note_id
    position: int | None                # absolute fret under the index finger; None if all open
    barre: bool


def shapes_for(notes: Sequence[Note], inst: Instrument, pins: Pins | None = None) -> list[Shape]:
    """Return every valid shape for ``notes`` sounding together, sorted.

    ``pins`` forces a note onto one ``(string, fret)``; pins for ids not in
    ``notes`` are ignored. The sort order is the solver's tie-break order.
    """
    shapes = []
    for assignment in _string_assignments(_candidates(notes, inst, pins)):
        for fingers, barre in _fingerings(assignment):
            if _in_reach(inst, assignment, fingers, barre):
                shapes.append(_shape(notes, inst, assignment, fingers, barre))
    # Each (assignment, fingering) pair is distinct, so there are no duplicates to drop.
    return sorted(shapes)


def why_unplayable(notes: Sequence[Note], inst: Instrument, pins: Pins | None = None) -> str:
    """Name the first rule group no shape can satisfy (call only when ``shapes_for`` is empty).

    Returns ``"out_of_range"``, ``"same_string"``, ``"too_many_fingers"`` or ``"too_wide"``.
    """
    if any(not inst.positions(n.pitch) for n in notes):
        return "out_of_range"
    assignments = list(_string_assignments(_candidates(notes, inst, pins)))
    if not assignments:
        return "same_string"
    if not any(True for a in assignments for _ in _fingerings(a)):
        return "too_many_fingers"
    return "too_wide"


def _candidates(notes: Sequence[Note], inst: Instrument, pins: Pins | None) -> dict[int, list[_Spot]]:
    """Map each distinct pitch to the spots it may use (rule 1, pins applied)."""
    pins = pins or {}
    pinned: dict[int, set[_Spot]] = {}
    for n in notes:
        pinned.setdefault(n.pitch, set())
        if n.id in pins:
            pinned[n.pitch].add(tuple(pins[n.id]))
    result = {}
    for pitch, wanted in pinned.items():
        spots = inst.positions(pitch)
        if wanted:
            # Unison notes share one spot, so two different pins for them can never both hold.
            spots = [s for s in spots if s in wanted] if len(wanted) == 1 else []
        result[pitch] = spots
    return result


def _string_assignments(candidates: dict[int, list[_Spot]]) -> Iterator[_Assignment]:
    """Yield every pitch -> spot choice with no two pitches on one string (rules 1-2)."""
    # Most-constrained pitch first: conflicts surface early and prune more.
    pitches = sorted(candidates, key=lambda p: (len(candidates[p]), p))
    chosen: _Assignment = {}
    used: set[int] = set()

    def extend(k: int) -> Iterator[_Assignment]:
        if k == len(pitches):
            yield dict(chosen)
            return
        pitch = pitches[k]
        for string, fret in candidates[pitch]:
            if string in used:
                continue
            chosen[pitch] = (string, fret)
            used.add(string)
            yield from extend(k + 1)
            used.discard(string)
            del chosen[pitch]

    yield from extend(0)


def _fingerings(assignment: _Assignment) -> Iterator[tuple[_Fingers, bool]]:
    """Yield every ``(fingers, barre)`` for a string assignment that obeys rules 3-7."""
    fingers: _Fingers = {p: 0 for p, (_, fret) in assignment.items() if fret == 0}
    # Walk fretted notes by fret, then from the highest-numbered string down. In this
    # order rules 4-6 reduce to: fingers never decrease, rise strictly between frets,
    # and repeat only as finger 1 on one fret (rule 5 puts the lower finger on the
    # higher-numbered string, which is the one visited first).
    fretted = sorted((fret, -string, pitch) for pitch, (string, fret) in assignment.items() if fret > 0)
    # higher[k]: distinct frets above fretted[k]'s fret, each needing a finger of its own.
    higher = [len({f for f, _, _ in fretted[k + 1:] if f > fretted[k][0]}) for k in range(len(fretted))]

    def extend(k: int, prev_fret: int, prev_finger: int) -> Iterator[tuple[_Fingers, bool]]:
        if k == len(fretted):
            barre_pitches = [p for p, f in fingers.items() if f == 1]
            if len(barre_pitches) < 2:
                yield dict(fingers), False
            elif _barre_is_clear(assignment, fingers, barre_pitches):
                yield dict(fingers), True
            return
        fret, _, pitch = fretted[k]
        shares_barre = fret == prev_fret and prev_finger == 1
        start = 1 if shares_barre else prev_finger + 1
        for finger in range(start, 5 - higher[k]):
            fingers[pitch] = finger
            yield from extend(k + 1, fret, finger)
        fingers.pop(pitch, None)

    yield from extend(0, 0, 0)


def _barre_is_clear(assignment: _Assignment, fingers: _Fingers, barre_pitches: list[int]) -> bool:
    """Rule 7: every other string inside the barre's span is fretted above the barre."""
    strings = [assignment[p][0] for p in barre_pitches]
    lo, hi = min(strings), max(strings)
    barre_fret = assignment[barre_pitches[0]][1]
    for pitch, (string, fret) in assignment.items():
        if fingers[pitch] != 1 and lo < string < hi and fret <= barre_fret:
            return False  # an open string or a note under the barre would be muted by it
    return True


def _in_reach(inst: Instrument, assignment: _Assignment, fingers: _Fingers, barre: bool) -> bool:
    """Rule 8: every pair of fretted notes on different fingers is within the hand's reach."""
    held = sorted((fingers[p], fret + inst.capo) for p, (_, fret) in assignment.items() if fret > 0)
    for a, (finger_lo, fret_lo) in enumerate(held):
        for finger_hi, fret_hi in held[a + 1:]:
            if finger_lo < finger_hi and not within_reach(inst, fret_lo, finger_lo, fret_hi, finger_hi, barre):
                return False
    return True


def _shape(notes: Sequence[Note], inst: Instrument, assignment: _Assignment,
           fingers: _Fingers, barre: bool) -> Shape:
    """Build the ``Shape`` for a valid assignment and fingering."""
    placements = tuple(sorted(
        Placement(n.id, *assignment[n.pitch], fingers[n.pitch]) for n in notes
    ))
    fretted = [(fingers[p], fret) for p, (_, fret) in assignment.items() if fret > 0]
    position = None
    if fretted:
        finger, fret = min(fretted)  # lowest finger, lowest fret on a tie
        # The index finger sits finger-1 frets below this note, but never behind fret 1.
        position = max(1, fret + inst.capo - (finger - 1))
    return Shape(placements, position, barre)
