"""The solver against pieces whose tab is known to be good.

Each number is pinned: a change to the solver that moves one fails here until the number
is changed on purpose. Fewer wrong notes and fewer close calls are better; say why in
the commit that changes them.
"""
from pathlib import Path

import pytest
from tabsolver.compare import compare_file
from tabsolver.instrument import PRESETS

REFERENCE = Path(__file__).parent / "reference" / "guitar"
# file: (notes, notes the solver puts elsewhere, close-call flags)
EXPECTED = {
    "after_rest.musicxml": (8, 1, 1),
    "ode_to_joy.musicxml": (15, 0, 4),
    "open_chords.musicxml": (52, 0, 0),
    "romanza.musicxml": (60, 4, 26),
    "scale_b_flat_major.musicxml": (13, 0, 2),
    "scale_c_major.musicxml": (12, 0, 7),
    "scale_e_minor_pentatonic.musicxml": (12, 0, 10),
    "scale_g_major.musicxml": (15, 0, 5),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_reference_piece(name):
    result = compare_file(REFERENCE / name, PRESETS["guitar"])
    assert (result.total, result.total - result.matched, result.close_calls) == EXPECTED[name]


def test_every_reference_file_is_pinned():
    assert {p.name for p in REFERENCE.glob("*.musicxml")} == set(EXPECTED)
