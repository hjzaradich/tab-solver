"""Reading the string and fret numbers a MusicXML file already carries."""
import xml.etree.ElementTree as ET

import pytest
from helpers import xml_note as n, xml_score, xml_tab
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score, read_tab, strip_tab, write_tab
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


@pytest.mark.parametrize("technical", [
    "<string>5</string>",                   # only a string
    "<fret>3</fret>",                       # only a fret
    "<string>5</string><fret>x</fret>",
    "<string>5</string><fret>-1</fret>",
    "<string>5</string><fret/>",
], ids=["only_string", "only_fret", "fret_x", "fret_minus_one", "empty_fret"])
def test_half_a_tab_or_an_unreadable_number_is_no_tab(tmp_path, technical):
    note_el = n("C", 4).replace("</note>", f"<notations><technical>{technical}</technical></notations></note>")
    assert read_tab(write(tmp_path, [note_el])) == {}


def test_reads_back_what_write_tab_wrote(tmp_path):
    src, dst = write(tmp_path, [n("C", 4) + n("E", 4, chord=True) + n("G", 4, dur=2)]), tmp_path / "out.musicxml"
    solution = solve(read_score(src, default_octave_shift=-1), G)
    write_tab(src, dst, solution, G)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


def test_bad_part_index(tmp_path):
    with pytest.raises(ValueError, match="part 2 out of range"):
        read_tab(write(tmp_path, [n("C", 4)]), part=2)


def test_strip_tab_removes_every_string_and_fret_and_nothing_else(tmp_path):
    slurred = xml_tab(n("C", 4), 5, 3).replace("<technical>", '<slur type="start"/><technical>')
    src, out = write(tmp_path, [slurred + xml_tab(n("D", 4), 4, 0)]), tmp_path / "stripped.musicxml"
    strip_tab(src, out)
    root = ET.parse(out).getroot()
    assert root.find(".//string") is None and root.find(".//fret") is None and root.find(".//technical") is None
    assert len(root.findall(".//slur")) == 1
    assert read_score(out) == read_score(src)
