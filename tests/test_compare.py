"""How far the solver agrees with a tab that is known to be good."""
from fractions import Fraction

import pytest

from helpers import seq, xml_note as n, xml_score, xml_tab
from tabsolver.compare import Agreement, Difference, compare, compare_file, format_agreement, main
from tabsolver.instrument import PRESETS
from tabsolver.solver import solve

G = PRESETS["guitar"]


def test_compare_counts_agreement_and_lists_what_differs():
    score = seq(60, 62, 64)                       # the solver plays 2/1, 2/3, 1/0
    solution = solve(score, G)
    result = compare(score, solution, {0: (2, 1), 1: (3, 7), 2: (1, 0), 99: (1, 1)})
    assert (result.total, result.matched) == (3, 2)        # id 99 is not in the score
    assert result.differences == (Difference(1, "1", Fraction(2), 62, (2, 3), (3, 7)),)
    assert result.close_calls == sum(f.kind == "close_call" for f in solution.flags)


def test_a_note_the_solver_could_not_place_is_a_difference():
    score = seq(100)                              # above the neck
    assert compare(score, solve(score, G), {0: (1, 20)}).differences[0].got is None


def test_a_reference_spot_the_instrument_does_not_have_is_a_difference():
    score = seq(60)
    result = compare(score, solve(score, G), {0: (9, 40)})
    assert (result.total, result.matched) == (1, 0)


def test_format_agreement():
    a = Agreement(3, 2, 1, (Difference(1, "1", Fraction(2), 62, (2, 3), (3, 7)),))
    assert format_agreement("piece.musicxml", a).splitlines() == [
        "piece.musicxml: 2 of 3 notes agree; close calls: 1",
        "  bar 1, beat 2: D4 on string 2 fret 3; the file has string 3 fret 7",
    ]
    b = Agreement(1, 0, 0, (Difference(0, "2", Fraction(5, 2), 100, None, (1, 20)),))
    assert format_agreement("x", b).splitlines()[1] == \
        "  bar 2, beat 2.5: E7 has no tab; the file has string 1 fret 20"


def piece(tmp_path, name="a_piece.musicxml"):
    """Written C4 D4 sound an octave lower on a guitar: the solver plays 5/3 and 4/0."""
    path = tmp_path / name
    path.write_text(xml_score([xml_tab(n("C", 4), 5, 3) + xml_tab(n("D", 4), 5, 5)]), encoding="utf-8")
    return path


def test_compare_file(tmp_path):
    result = compare_file(piece(tmp_path), G)
    assert (result.total, result.matched, result.differences[0].got) == (2, 1, (4, 0))


def test_main_prints_each_file_and_a_total(tmp_path, capsys):
    piece(tmp_path)
    assert main([str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("a_piece.musicxml: 1 of 2 notes agree; close calls: ")
    assert lines[1] == "  bar 1, beat 2: D3 on string 4 fret 0; the file has string 5 fret 5"
    assert lines[-1].startswith("Total: 1 of 2 notes agree (50.0%); close calls: ")


def test_main_takes_weights_and_refuses_unknown_ones(tmp_path, capsys):
    path = str(piece(tmp_path))
    assert main([path, "--weight", "shift_count=1.5", "--weight", "height=0.2"]) == 0
    assert main([path, "--weight", "nope=1"]) == 2
    assert "unknown weight 'nope'" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["shift_count=lots", "shift_count=nan", "shift_count=-1"])
def test_main_refuses_a_weight_that_is_not_a_number_zero_or_more(tmp_path, capsys, text):
    assert main([str(piece(tmp_path)), "--weight", text]) == 2
    assert capsys.readouterr().err == f"error: bad --weight '{text}'; expected NAME=NUMBER, zero or more\n"


def test_main_takes_an_endless_weight(tmp_path):
    # rest_reset=inf is the documented way to switch the rest rule off.
    assert main([str(piece(tmp_path)), "--weight", "rest_reset=inf"]) == 0


def test_main_errors(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    plain = tmp_path / "plain.musicxml"
    plain.write_text(xml_score([n("C", 4)]), encoding="utf-8")
    assert main([str(tmp_path / "missing.musicxml")]) == 2
    assert main([str(empty)]) == 2
    assert main([str(plain)]) == 2
    assert main([str(piece(tmp_path)), "--instrument", "banjo"]) == 2
    err = capsys.readouterr().err
    assert "no MusicXML files" in err and "plain.musicxml: no string and fret numbers" in err
