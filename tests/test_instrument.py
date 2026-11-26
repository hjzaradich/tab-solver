import pytest
from tabsolver.instrument import PRESETS, custom, fret_x, reach_limit, within_reach

G = PRESETS["guitar"]

def test_positions_standard_guitar():
    assert G.positions(64) == [(1, 0), (2, 5), (3, 9), (4, 14), (5, 19)]
    assert G.positions(40) == [(6, 0)]
    assert G.positions(39) == []

def test_positions_with_capo_are_relative_to_capo():
    capo2 = custom("E2 A2 D3 G3 B3 E4", capo=2)
    assert capo2.positions(64) == [(2, 3), (3, 7), (4, 12), (5, 17)]

def test_presets():
    assert PRESETS["bass-4"].positions(28) == [(4, 0)]
    assert len(PRESETS["guitar-7"].open_strings) == 7
    assert PRESETS["guitar-drop-d"].positions(38) == [(6, 0)]
    assert PRESETS["bass-5"].open_strings[-1] == 23

def test_reentrant_tuning():
    uke = custom("G4 C4 E4 A4", frets=12)
    assert uke.positions(60) == [(3, 0)]
    assert uke.positions(67) == [(2, 3), (3, 7), (4, 0)]

def test_fret_x():
    assert fret_x(0) == 0
    assert fret_x(12) == pytest.approx(0.5)

def test_reach_limits():
    assert reach_limit(G, 1, 4, False) == pytest.approx(fret_x(5) - fret_x(1))
    assert reach_limit(G, 1, 4, True) == pytest.approx(fret_x(4) - fret_x(1))
    assert reach_limit(G, 1, 2, False) == pytest.approx((fret_x(5) - fret_x(1)) / 2)

def test_within_reach_scales_with_position():
    assert within_reach(G, 1, 1, 5, 4, False)
    assert not within_reach(G, 1, 1, 6, 4, False)
    assert within_reach(G, 7, 1, 12, 4, False)
    assert not within_reach(G, 7, 1, 13, 4, False)
    assert not within_reach(G, 1, 1, 3, 2, False)
    assert within_reach(G, 3, 1, 5, 2, False)
    assert within_reach(G, 1, 1, 4, 4, True)
    assert not within_reach(G, 1, 1, 5, 4, True)

@pytest.mark.parametrize("kwargs", [
    {"frets": 0}, {"capo": 19}, {"capo": -1}, {"open_reach": 1}, {"barre_reach": 1},
])
def test_invalid_instruments_rejected(kwargs):
    with pytest.raises(ValueError):
        custom("E2 A2 D3 G3 B3 E4", **kwargs)

def test_empty_tuning_rejected():
    with pytest.raises(ValueError):
        custom("")


def test_custom_accepts_lower_case_tuning():
    # Item D: "e2 a2 d3" is the same tuning as "E2 A2 D3".
    assert custom("e2 a2 d3 g3 bb3 e4").open_strings == (64, 58, 55, 50, 45, 40)
