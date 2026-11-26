from dataclasses import replace
from fractions import Fraction
from helpers import note, seq
from tabsolver.instrument import PRESETS
from tabsolver.render import ascii_tab, format_beat, format_flags
from tabsolver.score import Score
from tabsolver.solver import Flag, solve

G = PRESETS["guitar"]

def test_scale_as_ascii():
    score = seq(48, 50, 52, 53, 55, 57, 59, 60)
    assert ascii_tab(score, solve(score, G), G).splitlines() == [
        "E|" + "---" * 8 + "|",
        "B|" + "---" * 6 + "0--1--" + "|",
        "G|" + "---" * 4 + "0--2--" + "---" * 2 + "|",
        "D|" + "---" + "0--2--3--" + "---" * 4 + "|",
        "A|" + "3--" + "---" * 7 + "|",
        "E|" + "---" * 8 + "|",
    ]

def test_unplayable_moment_is_marked():
    score = seq(48, 100, 50)
    lines = ascii_tab(score, solve(score, G), G).splitlines()
    assert len(lines) == 7
    assert lines[6] == "  " + "   " + "!"

def test_two_digit_frets_keep_columns_aligned():
    score = seq(76, 64)
    lines = ascii_tab(score, solve(score, G, pins={0: (1, 12)}), G).splitlines()
    assert lines[0].startswith("E|12-")
    assert len({len(line) for line in lines}) == 1

def test_format_flags():
    flags = [Flag("unplayable", "same_string", "22", Fraction(1), (4, 5), "F and G can only be played on the same string"),
             Flag("close_call", "close_call", "14", Fraction(5, 2), (9,), "E on string 1 fret 0; also string 2 fret 5 (+0.2)")]
    assert format_flags(flags).splitlines() == [
        "bar 22, beat 1: cannot be played: F and G can only be played on the same string",
        "bar 14, beat 2.5: close call: E on string 1 fret 0; also string 2 fret 5 (+0.2)",
    ]
    assert format_flags([]) == "No flags."

def test_format_beat():
    assert format_beat(Fraction(3)) == "3"
    assert format_beat(Fraction(5, 2)) == "2.5"
    assert format_beat(Fraction(4, 3)) == "1.333"

def test_long_score_wraps_at_measure_boundaries():
    notes = [replace(note(i, 48 + i % 5, onset=i), measure=str(i // 4 + 1)) for i in range(12)]
    score = Score.of(notes)
    text = ascii_tab(score, solve(score, G), G, width=20)
    blocks = text.split("\n\n")
    assert len(blocks) == 3
    assert all(len(line) <= 20 and line.endswith("|") for b in blocks for line in b.splitlines())


def test_mixed_chord_draws_placed_notes_and_marks_the_moment():
    # Item B: C3 E3 G3 are tabbed, the C1 below the range is flagged; both must show.
    score = Score.of([note(0, 48, 0), note(1, 52, 0), note(2, 55, 0), note(3, 24, 0)])
    sol = solve(score, G)
    lines = ascii_tab(score, sol, G).splitlines()
    assert len(lines) == 7 and lines[6].strip() == "!"
    drawn = {i: lines[p.string - 1][2:5].rstrip("-") for i, p in sol.placements.items()}
    assert sorted(drawn) == [0, 1, 2]
    assert all(drawn[i] == str(sol.placements[i].fret) for i in drawn)
