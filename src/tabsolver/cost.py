"""Costs the solver minimises: how awkward one shape is, and how far the hand moves.

``shape_cost`` scores a single hand shape (stretch, span, barre, height);
``move_cost`` scores going from one moment's shape to the next, and is infinite
when a note sounding in both moments would have to change place (a held note
cannot move); otherwise it is ``shift_cost`` of the two hand positions.
``Weights`` holds every tunable number in one place.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from tabsolver.instrument import Instrument, fret_x, reach_limit
from tabsolver.shapes import Shape


@dataclass(frozen=True)
class Weights:
    """Tunable cost weights."""
    stretch: float = 2.0            # per fret a finger sits away from one-finger-per-fret
    span: float = 1.0               # times the fraction of reach the shape uses
    barre: float = 1.0              # flat cost of a barre
    height: float = 0.1             # per fret of hand position
    shift_count: float = 1.0        # flat cost of any position change
    shift_dist: float = 0.25        # per fret the position moves
    close_call_margin: float = 0.15  # flag a note whose runner-up spot costs at most this much more
    rest_reset: float = 1.0         # quarter notes of silence that free the hand (inf: never)


def shape_cost(shape: Shape, inst: Instrument, w: Weights) -> float:
    """Awkwardness of one shape; 0.0 when nothing is fretted."""
    # Unison notes share a spot, so count each fretted (string, fret) once.
    fretted = {(p.string, p.fret): p.finger for p in shape.placements if p.fret > 0}
    if not fretted:
        return 0.0
    position = shape.position
    frets = [fret + inst.capo for _, fret in fretted]
    stretch = sum(abs(fret + inst.capo - (position + finger - 1))
                  for (_, fret), finger in fretted.items())
    span = (fret_x(max(frets)) - fret_x(min(frets))) / reach_limit(inst, 1, 4, shape.barre)
    return (w.stretch * stretch + w.span * span
            + w.barre * (1 if shape.barre else 0) + w.height * position)


def move_cost(a: Shape, b: Shape, w: Weights) -> float:
    """Cost of moving from ``a`` to ``b``; ``math.inf`` if a shared note would change place."""
    pa, pb = a.placements, b.placements
    i = j = 0
    # Both tuples are sorted by note_id, so a two-pointer merge finds shared ids without allocating.
    while i < len(pa) and j < len(pb):
        x, y = pa[i], pb[j]
        if x.note_id < y.note_id:
            i += 1
        elif x.note_id > y.note_id:
            j += 1
        else:
            if x != y:
                return math.inf
            i += 1
            j += 1
    return shift_cost(a.position, b.position, w)


def shift_cost(pos_a: int | None, pos_b: int | None, w: Weights) -> float:
    """Cost of the hand moving from position ``pos_a`` to ``pos_b``: the finite part of ``move_cost``.

    Public so the solver can price a move from positions alone once it knows no held
    note changes place; ``move_cost`` calls it, so there is one formula.
    """
    if pos_a is None or pos_b is None:
        return 0.0  # an open hand has no position to shift from or to
    if pos_a == pos_b:
        return 0.0
    return w.shift_count + w.shift_dist * abs(pos_a - pos_b)
