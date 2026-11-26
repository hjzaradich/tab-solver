"""``tabsolver.written``: key signatures, clefs, and printed accidentals <-> alterations."""

from dataclasses import dataclass
from fractions import Fraction

import pytest

from tabsolver.written import (ACCIDENTAL_OF_ALTER, ALTER_OF_ACCIDENTAL, TREBLE, derive_alters,
                               diatonic, from_diatonic, key_alterations, printed_accidentals,
                               staff_position)


@dataclass
class W:
    """A written note as the functions see it."""
    step: str
    octave: int
    alter: int = 0
    measure_index: int = 0
    onset: Fraction = Fraction(0)
    staff: int = 1


def bar(*notes, measure=0):
    """Notes one beat apart in one bar."""
    return [W(s, o, a, measure, Fraction(i)) for i, (s, o, a) in enumerate(notes)]


# --- key signatures ---

@pytest.mark.parametrize("fifths, expected", [
    (0, {}),
    (1, {"F": 1}),
    (3, {"F": 1, "C": 1, "G": 1}),
    (7, {s: 1 for s in "FCGDAEB"}),
    (-1, {"B": -1}),
    (-2, {"B": -1, "E": -1}),
    (-7, {s: -1 for s in "BEADGCF"}),
])
def test_key_alterations(fifths, expected):
    assert key_alterations(fifths) == expected


def test_accidental_names_and_alters_are_inverse():
    assert ACCIDENTAL_OF_ALTER == {0: "natural", 1: "sharp", -1: "flat", 2: "double-sharp",
                                   -2: "double-flat"}
    assert {v: k for k, v in ACCIDENTAL_OF_ALTER.items()} == ALTER_OF_ACCIDENTAL


# --- diatonic steps and clefs ---

def test_diatonic_round_trip():
    assert diatonic("C", 4) == 28 and diatonic("B", 3) == 27
    for index in range(0, 70):
        assert diatonic(*from_diatonic(index)) == index
    assert from_diatonic(diatonic("E", 4) + 2) == ("G", 4)
    assert from_diatonic(diatonic("C", 4) - 1) == ("B", 3)


@pytest.mark.parametrize("clef, step, octave, position", [
    (TREBLE, "E", 4, 0), (TREBLE, "F", 5, 8), (("F", 4, 0), "G", 2, 0), (("C", 3, 0), "C", 4, 4),
    (("G", 2, -1), "E", 3, 0),
])
def test_staff_position(clef, step, octave, position):
    assert staff_position(step, octave, clef) == position


# --- printed accidentals derived from the alterations ---

def test_three_sharps_c_sharp_needs_no_sign_c_natural_needs_a_natural_for_the_bar():
    notes = bar(("C", 5, 1), ("C", 5, 0), ("C", 5, 0), ("C", 5, 1)) + bar(("C", 5, 0), measure=1)
    printed = printed_accidentals(notes, [False] * 5, [3] * 5)
    # C# is in the key; the natural lasts for the bar (not for the next one); C# needs its sharp back.
    assert printed == [None, "natural", None, "sharp", "natural"]


def test_derived_per_octave():
    notes = bar(("F", 4, 1), ("F", 5, 0), ("F", 4, 1))
    assert printed_accidentals(notes, [False] * 3, [0] * 3) == ["sharp", None, None]


def test_a_continuation_gets_no_sign_but_keeps_its_alteration_in_force():
    notes = [W("F", 4, 1, 0, Fraction(0)), W("F", 4, 1, 1, Fraction(4)), W("F", 4, 0, 1, Fraction(6))]
    assert printed_accidentals(notes, [False, True, False], [0] * 3) == ["sharp", None, "natural"]


# --- alterations derived from the printed accidentals ---

def test_derive_alters_from_the_key_and_the_bar():
    notes = bar(("C", 5, 0), ("C", 5, 0), ("C", 5, 0), ("F", 4, 0)) + bar(("C", 5, 0), measure=1)
    printed = [None, "natural", None, None, None]
    # In three sharps: C#, then C natural for the rest of the bar, F#; the next bar starts over.
    assert derive_alters(notes, printed, [None] * 5, [3] * 5) == [1, 0, 0, 1, 1]


def test_derive_alters_printed_signs_win():
    notes = bar(("B", 4, 0), ("B", 4, 0), ("E", 5, 0), ("D", 5, 0))
    printed = ["flat", None, "double-sharp", None]
    assert derive_alters(notes, printed, [None] * 4, [0] * 4) == [-1, -1, 2, 0]


def test_derive_alters_continuation_takes_its_predecessors_alteration():
    notes = [W("F", 4, 0, 0, Fraction(0)), W("F", 4, 0, 1, Fraction(4)), W("F", 4, 0, 1, Fraction(6))]
    # The tied-over F# keeps F# in force on its line in bar 2, so the plain F after it is F#.
    assert derive_alters(notes, ["sharp", None, None], [None, 0, None], [0] * 3) == [1, 1, 1]


def test_printed_then_derived_is_the_identity():
    notes = (bar(("C", 5, 1), ("C", 5, 0), ("C", 5, 0), ("D", 5, -1), ("D", 5, -1), ("G", 4, 2))
             + bar(("C", 5, 0), ("F", 4, 0), measure=1))
    continues = [False] * len(notes)
    keys = [3] * len(notes)
    printed = printed_accidentals(notes, continues, keys)
    assert derive_alters(notes, printed, [None] * len(notes), keys) == [w.alter for w in notes]


def test_time_order_within_a_bar_not_document_order():
    # Voice 2 (after a backup) has an F# on beat 1; voice 1's plain F on beat 2 follows it in time.
    notes = [W("F", 4, 0, 0, Fraction(1)), W("F", 4, 1, 0, Fraction(0))]
    assert printed_accidentals(notes, [False, False], [0, 0]) == ["natural", "sharp"]
    assert derive_alters(notes, [None, "sharp"], [None, None], [0, 0]) == [1, 1]


# --- every staff has its own accidentals; keys are given per note ---

def test_an_accidental_holds_on_its_own_staff_only():
    # Staff 1 prints C#4; a plain C4 later in the bar on staff 2 is still C natural.
    notes = [W("C", 4, 1, 0, Fraction(0), 1), W("C", 4, 0, 0, Fraction(1), 2), W("C", 4, 1, 0, Fraction(2), 1)]
    assert printed_accidentals(notes, [False] * 3, [0] * 3) == ["sharp", None, None]
    assert derive_alters(notes, ["sharp", None, None], [None] * 3, [0] * 3) == [1, 0, 1]


def test_a_key_given_per_note_can_change_inside_a_bar():
    # A key change after the first note of a bar (mid-bar attributes): F, then F# by the key.
    notes = bar(("F", 4, 0), ("F", 5, 0))
    assert derive_alters(notes, [None, None], [None, None], [0, 1]) == [0, 1]
