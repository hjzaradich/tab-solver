"""A linked tab staff (notation above, the same notes again on a TAB staff) is folded away on load."""
import xml.etree.ElementTree as ET

import pytest
from helpers import xml_note as n, xml_rest, xml_score, xml_tab
from tabsolver.musicxml import read_notation, read_score, read_tab, to_plain_xml

ATTRS = ('<divisions>1</divisions><staves>2</staves>'
         '<clef number="1"><sign>G</sign><line>2</line></clef>'
         '<clef number="2"><sign>TAB</sign><line>5</line></clef>'
         '<staff-details number="2"><staff-lines>6</staff-lines></staff-details>')
BACK = "<backup><duration>4</duration></backup>"


def on(staff, step, octave=4, tab=None, **kw):
    text = n(step, octave, staff=staff, **kw)
    return xml_tab(text, *tab) if tab else text


UPPER = "".join(on(1, s) for s in "EFGA")
LOWER = "".join(on(2, s, tab=(2, f), voice=5) for s, f in zip("EFGA", (5, 6, 8, 10)))


def linked(tmp_path, upper=UPPER, lower=LOWER, attrs=ATTRS, name="linked.musicxml"):
    path = tmp_path / name
    path.write_text(xml_score([upper + BACK + lower], attributes=attrs), encoding="utf-8")
    return path


def test_a_linked_tab_staff_is_not_read_as_more_notes(tmp_path):
    assert [x.pitch for x in read_score(linked(tmp_path)).notes] == [64, 65, 67, 69]


def test_the_files_own_tab_moves_onto_the_notes(tmp_path):
    assert read_tab(linked(tmp_path)) == {0: (2, 5), 1: (2, 6), 2: (2, 8), 3: (2, 10)}


def test_to_plain_xml_writes_the_folded_file_and_says_so(tmp_path):
    out = tmp_path / "plain.musicxml"
    assert to_plain_xml(linked(tmp_path), out) is True
    root = ET.parse(out).getroot()
    assert len(list(root.iter("note"))) == 4
    assert [c.findtext("sign") for c in root.iter("clef")] == ["G"]
    assert root.find(".//staves") is None and root.find(".//staff-details") is None
    assert root.find(".//backup") is None
    plain = tmp_path / "one_staff.musicxml"
    plain.write_text(xml_score([n("C", 4)]), encoding="utf-8")
    assert to_plain_xml(plain, tmp_path / "copy.musicxml") is False


def test_tab_staff_notes_without_numbers_are_removed_all_the_same(tmp_path):
    path = linked(tmp_path, lower="".join(on(2, s, voice=7) for s in "EFGA"))
    assert len(read_score(path).notes) == 4 and read_tab(path) == {}


def test_a_tab_note_the_notation_does_not_have_stops_the_fold(tmp_path):
    path = linked(tmp_path, lower="".join(on(2, s, tab=(2, 5), voice=5) for s in "EFGB"))
    assert len(read_score(path).notes) == 8                 # as before this change: nothing is dropped
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False


def test_a_tab_staff_in_the_middle_of_the_bar_is_left_alone(tmp_path):
    path = linked(tmp_path, lower=LOWER + BACK + on(1, "C", dur=4, voice=2))
    assert len(read_score(path).notes) == 9
    out = tmp_path / "copy.musicxml"
    assert to_plain_xml(path, out) is False
    # The tree is exactly as loaded when the fold stops.
    assert ET.tostring(ET.parse(out).getroot()) == ET.tostring(ET.parse(path).getroot())


def test_chord_notes_each_find_their_own_number(tmp_path):
    upper = on(1, "C", dur=4) + on(1, "E", dur=4, chord=True)
    lower = on(2, "E", dur=4, tab=(2, 5), voice=5) + on(2, "C", dur=4, tab=(3, 5), voice=5, chord=True)
    assert read_tab(linked(tmp_path, upper, lower)) == {0: (3, 5), 1: (2, 5)}


def test_two_notes_of_one_pitch_are_paired_in_order(tmp_path):
    upper = on(1, "E", dur=4) + BACK + on(1, "E", dur=4, voice=2)
    lower = on(2, "E", dur=4, tab=(1, 0), voice=5) + BACK + on(2, "E", dur=4, tab=(2, 5), voice=6)
    path = linked(tmp_path, upper, lower)
    assert len(read_score(path).notes) == 2 and read_tab(path) == {0: (1, 0), 1: (2, 5)}


def test_a_note_with_its_own_numbers_keeps_them(tmp_path):
    path = linked(tmp_path, on(1, "E", dur=4, tab=(1, 0)), on(2, "E", dur=4, tab=(2, 5), voice=5))
    assert read_tab(path) == {0: (1, 0)}


def test_rests_and_directions_of_the_tab_staff_go_too(tmp_path):
    lower = (xml_rest(4, voice=5, staff=2)
             + "<direction><direction-type><words>let ring</words></direction-type><staff>2</staff></direction>")
    out = tmp_path / "plain.musicxml"
    assert to_plain_xml(linked(tmp_path, lower=lower), out) is True
    root = ET.parse(out).getroot()
    assert root.find(".//rest") is None and root.find(".//direction") is None


def test_a_tab_only_part_is_left_alone(tmp_path):
    attrs = "<divisions>1</divisions><clef><sign>TAB</sign><line>5</line></clef>"
    path = tmp_path / "tab_only.musicxml"
    path.write_text(xml_score(["".join(xml_tab(n(s, 4), 2, f) for s, f in zip("EFGA", (5, 6, 8, 10)))],
                              attributes=attrs), encoding="utf-8")
    assert len(read_score(path).notes) == 4 and len(read_tab(path)) == 4
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False


def test_a_tab_staff_above_the_notation_is_left_alone(tmp_path):
    attrs = ATTRS.replace('number="1"><sign>G</sign><line>2', 'number="1"><sign>TAB</sign><line>5') \
                 .replace('number="2"><sign>TAB</sign><line>5', 'number="2"><sign>G</sign><line>2')
    assert len(read_score(linked(tmp_path, attrs=attrs)).notes) == 8


def test_a_part_that_cannot_be_timed_is_left_for_the_reader_to_refuse(tmp_path):
    broken = UPPER.replace("<duration>1</duration>", "", 1)
    path = linked(tmp_path, upper=broken)
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False          # and does not raise
    with pytest.raises(ValueError, match="a note has no usable duration"):
        read_score(path)


def test_every_part_is_folded(tmp_path):
    one = xml_score([UPPER + BACK + LOWER], attributes=ATTRS)
    start, end = one.index('<part id="P1">'), one.index("</part>") + len("</part>")
    second = one[start:end].replace('id="P1"', 'id="P2"')
    text = (one[:end] + second + one[end:]).replace(
        "</score-part>", '</score-part><score-part id="P2"><part-name>Two</part-name></score-part>', 1)
    path = tmp_path / "two_linked.musicxml"
    path.write_text(text, encoding="utf-8")
    assert len(read_score(path).notes) == 4 and len(read_score(path, part=1).notes) == 4
    assert read_tab(path, part=1) == {0: (2, 5), 1: (2, 6), 2: (2, 8), 3: (2, 10)}


def test_a_rest_that_would_move_stops_the_fold(tmp_path):
    path = linked(tmp_path, lower=LOWER + BACK + xml_rest(4, voice=2, staff=1))
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False
    assert len(read_score(path).notes) == 8
    assert [r.onset for r in read_notation(path).rests] == [0]


def test_a_transpose_of_the_tab_staff_that_sets_the_octave_stops_the_fold(tmp_path):
    attrs = ATTRS + '<transpose number="2"><diatonic>0</diatonic><chromatic>0</chromatic>' \
                    '<octave-change>-1</octave-change></transpose>'
    path = linked(tmp_path, attrs=attrs)
    assert to_plain_xml(path, tmp_path / "copy.musicxml") is False
    # As before this task: the tab staff's transpose is the part's first, so all 8 sound an octave down.
    assert [x.pitch for x in read_score(path).notes] == [52, 52, 53, 53, 55, 55, 57, 57]
