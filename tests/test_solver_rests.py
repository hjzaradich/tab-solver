"""A rest frees the hand: silence of rest_reset quarter notes starts a new segment."""
import math
from fractions import Fraction

from helpers import note
from tabsolver.cost import Weights
from tabsolver.instrument import PRESETS
from tabsolver.score import Score
from tabsolver.solver import solve

G = PRESETS["guitar"]
# The old shift numbers, spelled out, so that retuning the defaults does not move these tests.
OLD = Weights(shift_count=3.0, shift_dist=0.5)


def phrases(gap):
    """A4 B4 C5 A4 in eighth notes, ``gap`` quarter notes of silence, then F4 E4 D4 C4."""
    first = [note(i, p, onset=Fraction(i, 2), dur=Fraction(1, 2)) for i, p in enumerate((69, 71, 72, 69))]
    second = [note(4 + i, p, onset=2 + gap + Fraction(i, 2), dur=Fraction(1, 2))
              for i, p in enumerate((65, 64, 62, 60))]
    return first, second


def f4(gap, weights=OLD, extra=()):
    first, second = phrases(gap)
    p = solve(Score.of(first + second + list(extra)), G, weights).placements[4]
    return p.string, p.fret


def test_a_rest_frees_the_hand():
    assert f4(8) == (1, 1)


def test_without_a_rest_the_hand_stays_where_it_was():
    assert f4(0) == (2, 6)


def test_a_rest_shorter_than_rest_reset_does_not_count():
    assert f4(Fraction(1, 2)) == (2, 6)


def test_a_rest_of_exactly_rest_reset_counts():
    assert f4(1) == (1, 1)


def test_rest_reset_can_be_switched_off():
    assert f4(8, Weights(shift_count=3.0, shift_dist=0.5, rest_reset=math.inf)) == (2, 6)


def test_a_ringing_bass_note_keeps_the_hand():
    assert f4(8, extra=[note(8, 40, onset=0, dur=14)]) == (2, 6)


def test_the_cost_is_that_of_the_two_halves():
    first, second = phrases(8)
    whole = solve(Score.of(first + second), G, OLD)
    assert whole.total_cost == solve(Score.of(first), G, OLD).total_cost + solve(Score.of(second), G, OLD).total_cost


def test_a_rest_before_a_note_that_cannot_be_played_still_frees_the_hand():
    first, second = phrases(8)
    # The note that starts after the rest is far too high for a guitar; the phrase follows it.
    high = note(8, 100, onset=10, dur=Fraction(1, 2))
    second = [note(n.id, n.pitch, onset=n.onset + Fraction(1, 2), dur=n.duration) for n in second]
    solution = solve(Score.of(first + [high] + second), G, OLD)
    assert 8 not in solution.placements                       # it stays, unplaced
    assert any(8 in f.note_ids for f in solution.flags)       # and flagged
    p = solution.placements[4]
    assert (p.string, p.fret) == (1, 1)
