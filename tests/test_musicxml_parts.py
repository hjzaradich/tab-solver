import zipfile

import pytest
from helpers import xml_note as n, xml_score
from tabsolver.musicxml import list_parts, read_score, to_plain_xml

TWO_PARTS = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise>
  <part-list>
    <score-part id="P1"><part-name>Guitar</part-name></score-part>
    <score-part id="P2"><part-name></part-name></score-part>
  </part-list>
  <part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes>{p1}</measure></part>
  <part id="P2"><measure number="1"><attributes><divisions>1</divisions></attributes>{p2}</measure></part>
</score-partwise>"""


def write(tmp_path, text, name="s.musicxml"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def write_mxl(path, inner_name, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml",
                   f'<container><rootfiles><rootfile full-path="{inner_name}"/></rootfiles></container>')
        z.writestr(inner_name, text)
    return path


def test_list_parts_single(tmp_path):
    parts = list_parts(write(tmp_path, xml_score([n("C", 4)])))
    assert len(parts) == 1
    assert parts == ["Guitar"]          # xml_score names its one part "Guitar"


def test_list_parts_names_and_fallback(tmp_path):
    p = write(tmp_path, TWO_PARTS.format(p1=n("E", 5), p2=n("E", 3)))
    assert list_parts(p) == ["Guitar", "Part 2"]


def test_list_parts_without_part_list_entries(tmp_path):
    text = xml_score([n("C", 4)]).replace(
        '<part-list><score-part id="P1"><part-name>Guitar</part-name></score-part></part-list>', "")
    assert list_parts(write(tmp_path, text)) == ["Part 1"]


def test_list_parts_blank_name_is_whitespace(tmp_path):
    text = xml_score([n("C", 4)]).replace("<part-name>Guitar</part-name>", "<part-name>  </part-name>")
    assert list_parts(write(tmp_path, text)) == ["Part 1"]


def test_list_parts_of_a_scanner_mxl(tmp_path):
    # As Audiveris 5.11 writes it: inner <name>.xml, empty part name, divisions 1, plain G clef.
    attrs = "<divisions>1</divisions><clef><sign>G</sign><line>2</line></clef>"
    text = xml_score([n("E", 5)], attrs).replace("<part-name>Guitar</part-name>", "<part-name/>")
    src = write_mxl(tmp_path / "Scan.mxl", "Scan.xml", text)
    assert list_parts(src) == ["Part 1"]
    dst = tmp_path / "plain.musicxml"
    to_plain_xml(src, dst)
    assert list_parts(dst) == ["Part 1"]
    assert read_score(dst, default_octave_shift=-1).notes[0].pitch == 64   # guitar reads an octave down


def test_to_plain_xml_from_mxl(tmp_path):
    src = write_mxl(tmp_path / "s.mxl", "score.xml", xml_score([n("C", 4) + n("D", 4, tie="start"),
                                                                 n("D", 4, tie="stop")]))
    dst = tmp_path / "out.musicxml"
    to_plain_xml(src, dst)
    assert read_score(dst) == read_score(src)
    assert dst.read_text(encoding="utf-8").startswith("<?xml")
    assert not zipfile.is_zipfile(dst)


def test_to_plain_xml_from_text_keeps_unicode(tmp_path):
    text = xml_score([n("C", 4)]).replace("Guitar", "Guitarra española")
    dst = tmp_path / "out.musicxml"
    to_plain_xml(write(tmp_path, text), dst)
    assert dst.read_bytes().startswith(b"<?xml")
    assert list_parts(dst) == ["Guitarra española"]


def test_list_parts_rejects_timewise(tmp_path):
    with pytest.raises(ValueError, match="score-timewise"):
        list_parts(write(tmp_path, "<score-timewise/>"))


def test_list_parts_unreadable_files(tmp_path):
    with pytest.raises(ValueError, match="not valid XML"):
        list_parts(write(tmp_path, "hello"))
    bad = tmp_path / "bad.mxl"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="not a valid compressed MusicXML file"):
        list_parts(bad)
    with pytest.raises(ValueError, match="not valid XML"):
        to_plain_xml(write(tmp_path, "hello"), tmp_path / "out.musicxml")
    with pytest.raises(FileNotFoundError):
        list_parts(tmp_path / "gone.musicxml")
