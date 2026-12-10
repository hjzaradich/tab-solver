import pytest
from helpers import note, seq
from tabsolver.cost import Weights
from tabsolver.instrument import PRESETS
from tabsolver.score import Score
from tabsolver.solver import solve

G = PRESETS["guitar"]

def test_alternatives_for_a_lone_note():
    alts = solve(seq(64), G).alternatives[0]
    assert [(a.string, a.fret) for a in alts] == [(1, 0), (2, 5), (3, 9), (4, 14), (5, 19)]
    assert [a.extra_cost for a in alts] == pytest.approx([0.0, 0.2, 0.6, 1.1, 1.6])

def test_close_call_flag_and_message():
    # B3: the runner-up (string 3 fret 4) costs +0.1, inside the default margin of 0.15
    flags = solve(seq(59), G).flags
    assert [(f.kind, f.note_ids) for f in flags] == [("close_call", (0,))]
    assert flags[0].message == "B on string 2 fret 0; also string 3 fret 4 (+0.1)"

def test_default_margin_ignores_a_runner_up_that_is_clearly_worse():
    # E4's runner-up is +0.2: flagged with a margin of 0.5, not with the default
    assert solve(seq(64), G).flags == []
    flags = solve(seq(64), G, Weights(close_call_margin=0.5)).flags
    assert flags[0].message == "E on string 1 fret 0; also string 2 fret 5 (+0.2)"

def test_margin_controls_the_flag():
    # B3's runner-up is +0.1: flagged with the default margin, not with a margin of 0.05
    assert [f.kind for f in solve(seq(59), G).flags] == ["close_call"]
    assert solve(seq(59), G, Weights(close_call_margin=0.05)).flags == []

def test_note_with_one_position_has_one_alternative_and_no_flag():
    sol = solve(seq(40), G)
    assert [(a.string, a.fret) for a in sol.alternatives[0]] == [(6, 0)]
    assert sol.flags == []

def test_alternatives_respect_held_notes():
    # over a held low F, the A can only be string 1 fret 5
    sol = solve(Score.of([note(0, 41, 0, 4), note(1, 69, 1)]), G)
    assert [(a.string, a.fret) for a in sol.alternatives[1]] == [(1, 5)]

def test_first_alternative_is_the_chosen_placement():
    score = seq(48, 52, 55, 60, 64, 67)
    sol = solve(score, G)
    for n in score.notes:
        first, p = sol.alternatives[n.id][0], sol.placements[n.id]
        assert (first.string, first.fret, first.extra_cost) == (p.string, p.fret, 0.0)

def test_flag_order_within_one_moment():
    # beat 2 is a chord (B, E) that forces the held F to be let go, and both chord notes are close calls
    sol = solve(Score.of([note(0, 41, 0, 4), note(1, 71, 1), note(2, 64, 1)]), G)
    assert [(f.kind, f.reason, f.beat, f.note_ids) for f in sol.flags] == [
        ("unplayable", "held_note", 2, (1, 2)),
        ("close_call", "close_call", 2, (1,)),
        ("close_call", "close_call", 2, (2,)),
    ]

def test_dropped_note_has_no_alternatives():
    sol = solve(seq(48, 100, 50), G)
    assert sorted(sol.alternatives) == [0, 2]

def test_released_held_note_keeps_its_alternatives():
    # the F is let go at beat 2, but keeps the list from the moment it started
    sol = solve(Score.of([note(0, 41, 0, 4), note(1, 71, 1)]), G)
    assert [(a.string, a.fret, a.extra_cost) for a in sol.alternatives[0]] == [(6, 1, 0.0)]

def test_pinned_note_offers_only_its_pin():
    sol = solve(seq(64), G, pins={0: (2, 5)})
    assert [(a.string, a.fret) for a in sol.alternatives[0]] == [(2, 5)]
