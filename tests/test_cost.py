import math
import pytest
from helpers import note
from tabsolver.cost import Weights, move_cost, shape_cost, shift_cost
from tabsolver.instrument import PRESETS, fret_x
from tabsolver.shapes import shapes_for

G, W = PRESETS["guitar"], Weights()

def pick(notes, want):
    return next(s for s in shapes_for(notes, G)
                if {(p.string, p.fret, p.finger) for p in s.placements} == want)

def test_open_shape_is_free():
    assert shape_cost(pick([note(0, 64)], {(1, 0, 0)}), G, W) == 0

def test_single_fretted_note_costs_its_height():
    assert shape_cost(pick([note(0, 64)], {(2, 5, 4)}), G, W) == pytest.approx(0.2)
    assert shape_cost(pick([note(0, 64)], {(2, 5, 1)}), G, W) == pytest.approx(0.5)

def test_finger_off_its_fret_costs_stretch():
    # finger 4 on fret 3: position 1, natural fret 4, one fret off
    assert shape_cost(pick([note(0, 48)], {(5, 3, 4)}), G, W) == pytest.approx(2.0 + 0.1)

def test_c_major_cost():
    c = pick([note(i, p) for i, p in enumerate((48, 52, 55, 60, 64))],
             {(5, 3, 3), (4, 2, 2), (3, 0, 0), (2, 1, 1), (1, 0, 0)})
    span = (fret_x(3) - fret_x(1)) / (fret_x(5) - fret_x(1))
    assert shape_cost(c, G, W) == pytest.approx(0.1 + span)

def test_barre_adds_its_weight():
    f = pick([note(0, 41), note(1, 60)], {(6, 1, 1), (2, 1, 1)})
    assert f.barre and shape_cost(f, G, W) == pytest.approx(1.0 + 0.1)

def test_move_costs():
    low = pick([note(0, 60)], {(2, 1, 1)})
    high = pick([note(1, 64)], {(2, 5, 1)})
    open_e = pick([note(2, 64)], {(1, 0, 0)})
    assert move_cost(low, high, W) == pytest.approx(1.0 + 0.25 * 4)
    assert move_cost(low, low, W) == 0
    assert move_cost(low, open_e, W) == 0 and move_cost(open_e, high, W) == 0

def test_shift_cost_depends_only_on_positions():
    assert shift_cost(1, 5, W) == pytest.approx(1.0 + 0.25 * 4)
    assert shift_cost(5, 1, W) == shift_cost(1, 5, W)
    assert shift_cost(7, 7, W) == 0.0
    assert shift_cost(None, 5, W) == 0.0 and shift_cost(5, None, W) == 0.0
    assert shift_cost(None, None, W) == 0.0
    custom = Weights(shift_count=1.0, shift_dist=2.0)
    assert shift_cost(2, 5, custom) == pytest.approx(1.0 + 2.0 * 3)

def test_move_cost_is_shift_cost_when_no_held_note_moves():
    low = pick([note(0, 60)], {(2, 1, 1)})
    high = pick([note(1, 64)], {(2, 5, 1)})
    assert move_cost(low, high, W) == shift_cost(low.position, high.position, W)

def test_held_note_must_not_move():
    a = pick([note(0, 64)], {(2, 5, 4)})
    b = pick([note(0, 64)], {(2, 5, 1)})
    c = pick([note(0, 64)], {(3, 9, 4)})
    assert move_cost(a, b, W) == math.inf and move_cost(a, c, W) == math.inf
    assert move_cost(a, a, W) == 0
