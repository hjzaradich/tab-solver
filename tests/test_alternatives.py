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
    flags = solve(seq(64), G).flags
    assert [(f.kind, f.note_ids) for f in flags] == [("close_call", (0,))]
    assert flags[0].message == "E on string 1 fret 0; also string 2 fret 5 (+0.2)"

def test_margin_controls_the_flag():
    assert solve(seq(64), G, Weights(close_call_margin=0.1)).flags == []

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

def test_pinned_note_offers_only_its_pin():
    sol = solve(seq(64), G, pins={0: (2, 5)})
    assert [(a.string, a.fret) for a in sol.alternatives[0]] == [(2, 5)]
