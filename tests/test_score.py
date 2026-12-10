from fractions import Fraction
from helpers import note, seq
from tabsolver.score import Score, moments

def test_sequence_has_one_moment_per_note():
    ms = moments(seq(60, 62, 64))
    assert [m.starting for m in ms] == [(0,), (1,), (2,)]
    assert [m.sounding for m in ms] == [(0,), (1,), (2,)]

def test_chord_shares_a_moment():
    ms = moments(Score.of([note(0, 60), note(1, 64), note(2, 67)]))
    assert len(ms) == 1 and ms[0].starting == (0, 1, 2)

def test_held_note_keeps_sounding():
    s = Score.of([note(0, 41, onset=0, dur=4), note(1, 60, onset=0), note(2, 62, onset=1)])
    ms = moments(s)
    assert ms[1].starting == (2,)
    assert ms[1].sounding == (0, 2)

def test_note_stops_sounding_at_its_end():
    s = Score.of([note(0, 41, onset=0, dur=1), note(1, 60, onset=1)])
    assert moments(s)[1].sounding == (1,)

def test_grace_note_is_its_own_moment():
    s = Score.of([note(0, 62, onset=1, dur=0, grace=True), note(1, 64, onset=1),
                  note(2, 41, onset=0, dur=4)])
    ms = moments(s)
    assert [m.starting for m in ms] == [(2,), (0,), (1,)]
    assert ms[1].sounding == (0, 2)
    assert ms[2].sounding == (1, 2)

def test_fractional_onsets():
    s = Score.of([note(0, 60, onset=Fraction(1, 3)), note(1, 62, onset=Fraction(2, 3))])
    assert [m.onset for m in moments(s)] == [Fraction(1, 3), Fraction(2, 3)]


# --- final fix wave, item C: by_id is a lookup, not a scan ---

def test_by_id_is_fast_on_a_long_score():
    import time
    score = seq(*[60] * 5000)
    t0 = time.perf_counter()
    for i in range(5000):
        assert score.by_id(i).id == i
    assert time.perf_counter() - t0 < 0.2

def test_by_id_missing_raises_key_error():
    import pytest
    with pytest.raises(KeyError):
        seq(60, 62).by_id(7)

def test_score_equality_hash_and_repr_unchanged():
    a, b = seq(60, 62, 64), seq(60, 62, 64)
    assert a == b and hash(a) == hash(b) and a != seq(60, 62)
    assert repr(a) == f"Score(notes={a.notes!r})"
    a.by_id(0)  # using the lookup changes nothing visible
    assert a == b and hash(a) == hash(b)


def test_rest_before_counts_the_silence_before_a_moment():
    score = Score.of([note(0, 60, onset=0), note(1, 62, onset=1), note(2, 64, onset=4)])
    assert [m.rest_before for m in moments(score)] == [0, 0, 2]


def test_no_rest_while_a_note_rings():
    score = Score.of([note(0, 40, onset=0, dur=8), note(1, 64, onset=0), note(2, 65, onset=4)])
    assert [m.rest_before for m in moments(score)] == [0, 0]


def test_a_grace_note_after_a_rest_takes_the_rest():
    score = Score.of([note(0, 60, onset=0), note(1, 62, onset=4, dur=0, grace=True), note(2, 64, onset=4)])
    assert [m.rest_before for m in moments(score)] == [0, 3, 0]
