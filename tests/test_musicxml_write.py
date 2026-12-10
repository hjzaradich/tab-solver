import zipfile
import xml.etree.ElementTree as ET
import pytest
from helpers import xml_note as n, xml_score
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score, write_tab
from tabsolver.solver import solve

G = PRESETS["guitar"]

def run(tmp_path, text):
    src, dst = tmp_path / "in.musicxml", tmp_path / "out.musicxml"
    src.write_text(text, encoding="utf-8")
    score = read_score(src, default_octave_shift=-1)
    write_tab(src, dst, solve(score, G), G)
    return src, dst, ET.parse(dst).getroot()

def on_staff(root, number):
    return [x for x in root.iter("note") if x.find("pitch") is not None and (x.findtext("staff") or "1") == number]

def frets(root, number="2"):
    """The string and fret of each pitched note on a staff; by default the tab staff."""
    return [(x.findtext("notations/technical/string"), x.findtext("notations/technical/fret"))
            for x in on_staff(root, number)]

def test_every_note_gets_string_and_fret(tmp_path):
    _, _, root = run(tmp_path, xml_score([n("C", 4) + n("D", 4) + n("E", 4)]))
    assert frets(root) == [("5", "3"), ("4", "0"), ("4", "2")]

def test_write_tab_marks_every_tied_segment(tmp_path):
    _, _, root = run(tmp_path, xml_score([n("C", 4, dur=4, tie="start"), n("C", 4, dur=4, tie="stop")]))
    assert frets(root) == [("5", "3"), ("5", "3")]

def test_unplaced_note_gets_no_tab_and_loses_stale_tab(tmp_path):
    stale = n("C", 8).replace("</note>", "<notations><technical><string>1</string><fret>9</fret></technical></notations></note>")
    _, _, root = run(tmp_path, xml_score([n("C", 4) + stale]))
    assert frets(root) == [("5", "3")]                      # the unplaced C8 is a rest on the tab staff
    assert frets(root, "1") == [(None, None), (None, None)]  # and keeps no stale tab on its own staff

def test_output_reads_back_as_the_same_score(tmp_path):
    src, dst, _ = run(tmp_path, xml_score([n("C", 4) + n("E", 4, chord=True) + n("G", 4, dur=2)]))
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)

def test_existing_notations_are_kept(tmp_path):
    slurred = n("C", 4).replace("</note>", '<notations><slur type="start"/></notations></note>')
    _, _, root = run(tmp_path, xml_score([slurred]))
    note_el, copy = on_staff(root, "1")[0], on_staff(root, "2")[0]
    assert note_el.find("notations/slur") is not None and note_el.find("notations/technical") is None
    assert len(note_el.findall("notations")) == 1
    assert [c.tag for c in copy.find("notations")] == ["technical"]

def test_the_lyric_stays_on_the_note_and_not_on_the_copy(tmp_path):
    lyric = n("C", 4).replace("</note>", "<lyric><text>la</text></lyric></note>")
    _, _, root = run(tmp_path, xml_score([lyric]))
    note_el, copy = on_staff(root, "1")[0], on_staff(root, "2")[0]
    assert note_el.findtext("lyric/text") == "la" and note_el.find("notations") is None
    assert copy.find("lyric") is None and [c.tag for c in copy.find("notations")] == ["technical"]
    assert [c.tag for c in copy][-1] == "notations"

def test_output_has_xml_declaration(tmp_path):
    _, dst, _ = run(tmp_path, xml_score([n("C", 4)]))
    assert dst.read_bytes().startswith(b"<?xml")

def test_mxl_source(tmp_path):
    src, dst = tmp_path / "in.mxl", tmp_path / "out.musicxml"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("META-INF/container.xml",
                   '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
        z.writestr("score.xml", xml_score([n("C", 4) + n("D", 4)]))
    write_tab(src, dst, solve(read_score(src, default_octave_shift=-1), G), G)
    assert dst.read_bytes().startswith(b"<?xml")
    assert frets(ET.parse(dst).getroot()) == [("5", "3"), ("4", "0")]

def test_several_notations_are_untouched_and_the_copy_has_one(tmp_path):
    two = n("C", 4).replace("</note>", '<notations><slur type="start"/></notations>'
                                       "<notations><fermata/></notations></note>")
    _, _, root = run(tmp_path, xml_score([two]))
    first, second = on_staff(root, "1")[0].findall("notations")
    assert first.find("technical") is None and first.find("slur") is not None
    assert second.find("technical") is None and second.find("fermata") is not None
    copy = on_staff(root, "2")[0]
    assert [[c.tag for c in nt] for nt in copy.findall("notations")] == [["technical"]]
    assert frets(root) == [("5", "3")]

def test_unplaced_note_keeps_other_technical_children(tmp_path):
    fingered = n("C", 8).replace("</note>", "<notations><technical><fingering>2</fingering>"
                                            "<string>1</string><fret>9</fret></technical></notations></note>")
    _, _, root = run(tmp_path, xml_score([fingered]))
    technical = next(root.iter("note")).find("notations/technical")
    assert [c.tag for c in technical] == ["fingering"]

def test_unplaced_note_loses_emptied_notations(tmp_path):
    stale = n("C", 8).replace("</note>", "<notations><technical><string>1</string><fret>9</fret>"
                                         "</technical></notations></note>")
    _, _, root = run(tmp_path, xml_score([stale]))
    assert next(root.iter("note")).find("notations") is None

def test_bad_part_index(tmp_path):
    src = tmp_path / "in.musicxml"
    src.write_text(xml_score([n("C", 4)]), encoding="utf-8")
    solution = solve(read_score(src), G)
    with pytest.raises(ValueError, match="part 2 out of range; the score has 1 part"):
        write_tab(src, tmp_path / "out.musicxml", solution, G, part=2)
    with pytest.raises(ValueError, match="part 2 out of range; the score has 1 part"):
        read_score(src, part=2)
