"""Reading the string and fret numbers a MusicXML file already carries."""
import pytest
from helpers import xml_note as n, xml_score, xml_tab
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score, read_tab, write_tab
from tabsolver.solver import solve

G = PRESETS["guitar"]


def write(tmp_path, measures):
    path = tmp_path / "tabbed.musicxml"
    path.write_text(xml_score(measures), encoding="utf-8")
    return path


def test_reads_the_string_and_fret_of_each_note(tmp_path):
    src = write(tmp_path, [xml_tab(n("C", 4), 5, 3) + n("D", 4) + xml_tab(n("E", 4), 4, 2)])
    assert read_tab(src) == {0: (5, 3), 2: (4, 2)}


def test_a_tied_note_has_one_entry_under_its_first_id(tmp_path):
    src = write(tmp_path, [xml_tab(n("C", 4, dur=4, tie="start"), 5, 3),
                           xml_tab(n("C", 4, dur=4, tie="stop"), 5, 3) + xml_tab(n("D", 4), 4, 0)])
    assert read_tab(src) == {0: (5, 3), 2: (4, 0)}


def test_half_a_tab_or_an_unreadable_number_is_no_tab(tmp_path):
    only_string = n("C", 4).replace("</note>", "<notations><technical><string>5</string></technical></notations></note>")
    src = write(tmp_path, [only_string + xml_tab(n("D", 4), 4, "x")])
    assert read_tab(src) == {}


def test_reads_back_what_write_tab_wrote(tmp_path):
    src, dst = write(tmp_path, [n("C", 4) + n("E", 4, chord=True) + n("G", 4, dur=2)]), tmp_path / "out.musicxml"
    solution = solve(read_score(src, default_octave_shift=-1), G)
    write_tab(src, dst, solution)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


def test_bad_part_index(tmp_path):
    with pytest.raises(ValueError, match="part 2 out of range"):
        read_tab(write(tmp_path, [n("C", 4)]), part=2)
