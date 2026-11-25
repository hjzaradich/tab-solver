import time
import pytest
from helpers import note, seq
from tabsolver.instrument import PRESETS
from tabsolver.score import Score
from tabsolver.solver import solve

G = PRESETS["guitar"]

def tab(sol):
    return [(p.string, p.fret) for _, p in sorted(sol.placements.items())]

def test_c_major_scale_sits_in_open_position():
    sol = solve(seq(48, 50, 52, 53, 55, 57, 59, 60), G)
    assert tab(sol) == [(5, 3), (4, 0), (4, 2), (4, 3), (3, 0), (3, 2), (2, 0), (2, 1)]
    assert not [f for f in sol.flags if f.kind == "unplayable"]

def test_every_placement_sounds_the_right_pitch():
    score = seq(52, 55, 59, 64, 67, 71, 76, 79)
    sol = solve(score, G)
    for n in score.notes:
        p = sol.placements[n.id]
        assert G.open_strings[p.string - 1] + p.fret == n.pitch

def test_held_bass_constrains_the_melody():
    score = Score.of([note(0, 41, 0, 4), note(1, 60, 0), note(2, 62, 1), note(3, 64, 2), note(4, 69, 3)])
    sol = solve(score, G)
    assert (sol.placements[0].string, sol.placements[0].fret) == (6, 1)
    assert (sol.placements[4].string, sol.placements[4].fret) == (1, 5)
    assert all(sol.placements[i].fret <= 5 for i in range(5))
    assert not [f for f in sol.flags if f.kind == "unplayable"]

def test_held_note_that_must_be_released_is_flagged():
    sol = solve(Score.of([note(0, 41, 0, 4), note(1, 71, 1)]), G)
    bad = [f for f in sol.flags if f.kind == "unplayable"]
    assert [(f.reason, f.note_ids) for f in bad] == [("held_note", (1,))]
    assert bad[0].message == "F would have to be let go to play B"
    assert (sol.placements[0].string, sol.placements[0].fret) == (6, 1)
    assert 1 in sol.placements

def test_held_bass_still_constrains_after_a_skipped_moment():
    # beat 2 is out of range and dropped; the low F still rings into beat 3
    score = Score.of([note(0, 41, 0, 4), note(1, 100, 1), note(2, 69, 2)])
    sol = solve(score, G)
    bad = [f for f in sol.flags if f.kind == "unplayable"]
    assert [(f.reason, f.note_ids) for f in bad] == [("out_of_range", (1,))]
    assert (sol.placements[2].string, sol.placements[2].fret) == (1, 5)
    # A lone A4 would also choose string 1 fret 5, so only the alternatives show the F still
    # constrains beat 3: without it, string 2 fret 10 and higher would be offered too.
    assert [(a.string, a.fret) for a in sol.alternatives[2]] == [(1, 5)]

def test_released_held_note_is_not_checked_against_later_moments():
    # B at beat 2 forces the F to be let go; the B at beat 3 must not clash with the F again
    score = Score.of([note(0, 41, 0, 4), note(1, 71, 1), note(2, 71, 2)])
    sol = solve(score, G)
    bad = [f for f in sol.flags if f.kind == "unplayable"]
    assert [(f.reason, f.note_ids) for f in bad] == [("held_note", (1,))]
    assert sorted(sol.placements) == [0, 1, 2]

def test_out_of_range_note_is_flagged_and_left_untabbed():
    sol = solve(seq(48, 100, 50), G)
    bad = [f for f in sol.flags if f.kind == "unplayable"]
    assert [(f.reason, f.note_ids, f.beat) for f in bad] == [("out_of_range", (1,), 2)]
    assert sorted(sol.placements) == [0, 2]

def test_out_of_range_flood():
    sol = solve(seq(*[100] * 50), G)
    assert len(sol.flags) == 50 and not sol.placements

def test_same_string_clash_is_flagged():
    sol = solve(Score.of([note(0, 41), note(1, 43)]), G)
    assert [f.reason for f in sol.flags] == ["same_string"]
    assert sol.flags[0].message == "F and G can only be played on the same string"

def test_unison_shares_one_placement():
    sol = solve(Score.of([note(0, 41), note(1, 41)]), G)
    assert not sol.flags
    assert tab(sol) == [(6, 1), (6, 1)]

def test_grace_note_is_placed():
    sol = solve(Score.of([note(0, 62, 0, 0, grace=True), note(1, 64, 0)]), G)
    assert sorted(sol.placements) == [0, 1]
    assert not [f for f in sol.flags if f.kind == "unplayable"]

def test_pin_is_obeyed():
    sol = solve(seq(64), G, pins={0: (2, 5)})
    assert tab(sol) == [(2, 5)]

def test_pin_changes_its_neighbours():
    free = solve(seq(60, 64, 67), G)
    pinned = solve(seq(60, 64, 67), G, pins={1: (3, 9)})
    assert tab(pinned)[1] == (3, 9)
    assert tab(pinned) != tab(free)
    assert pinned.total_cost >= free.total_cost

@pytest.mark.parametrize("pins", [{0: (1, 3)}, {9: (1, 0)}])
def test_bad_pins_rejected(pins):
    with pytest.raises(ValueError):
        solve(seq(64), G, pins=pins)

def test_other_instruments():
    assert tab(solve(seq(28, 33), PRESETS["bass-4"])) == [(4, 0), (3, 0)]
    assert tab(solve(seq(35), PRESETS["guitar-7"])) == [(7, 0)]

def test_empty_score():
    sol = solve(Score.of([]), G)
    assert not sol.placements and not sol.flags and sol.total_cost == 0

def test_three_hundred_notes_in_reasonable_time():
    start = time.perf_counter()
    solve(seq(*([48, 50, 52, 53, 55, 57, 59, 60, 62, 64] * 30)), G)
    assert time.perf_counter() - start < 5
