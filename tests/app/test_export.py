import json
import logging
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tabapp.instrument_config import InstrumentConfig
from tabapp.project import ProjectData, save_project
from tabapp.session import EXPORT_FORMATS, Session, SessionError
from tabapp.settings import data_dir

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"


@pytest.fixture
def session():
    s = Session()
    yield s
    s.close()


def saved_project(session, tmp_path, name="p.tabproj"):
    dst = tmp_path / name
    session.export_to("project", dst)
    return dst


def edit_project(path, **changes):
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc.update(changes)
    path.write_text(json.dumps(doc), encoding="utf-8")


def state(session):
    v = json.loads(json.dumps(session.view()))
    v.pop("notices")
    if v["score"]:
        v["score"]["stats"].pop("solve_ms")
    return v


def same_but_kind(a, b):
    """Equal views, except that a reopened project says kind "project" (and the two sessions'
    own counters, revision and document id, which a part change raises)."""
    va, vb = state(a), state(b)
    for key in ("kind", "revision", "id"):
        va["document"].pop(key), vb["document"].pop(key)
    return va == vb


# --- Exports ---

def test_formats():
    assert EXPORT_FORMATS == ("musicxml", "text", "project")


@pytest.mark.parametrize("fmt", EXPORT_FORMATS)
def test_export_needs_a_document(session, fmt):
    with pytest.raises(SessionError) as e:
        session.export(fmt)
    assert str(e.value) == "Open a piece first."


def test_export_musicxml(session):
    session.open_path(STUDY)
    name, data = session.export("musicxml")
    assert name == "study.tab.musicxml"
    root = ET.fromstring(data)
    pitched = [n for n in root.iter("note") if n.find("pitch") is not None]
    upper = [n for n in pitched if (n.findtext("staff") or "1") == "1"]
    lower = [n for n in pitched if n.findtext("staff") == "2"]
    assert len(upper) == 16 and len(lower) == 16 and len(pitched) == 32
    assert all(n.find("notations/technical/fret") is None for n in upper)
    assert all(n.findtext("notations/technical/fret") is not None for n in lower)


def test_export_musicxml_uses_the_open_part_and_leaves_no_files(session, tmp_path):
    work = tmp_path / "work"
    s = Session(work_dir=work)
    try:
        s.open_path(STUDY)
        before = sorted(p.name for p in work.rglob("*"))
        s.export("musicxml")
        s.export("text")
        s.export("project")
        assert sorted(p.name for p in work.rglob("*")) == before
    finally:
        s.close()


def test_export_text(session):
    session.open_path(STUDY)
    name, data = session.export("text")
    text = data.decode("utf-8")
    lines = text.splitlines()
    assert name == "study.tab.txt"
    assert lines[0] == "study.musicxml" and lines[1] == "guitar: E2 A2 D3 G3 B3 E4"
    assert lines[2] == "" and lines[3].startswith("E|")
    assert "bar 4, beat 3: cannot be played: F would have to be let go to play B" in lines
    assert text.endswith("\n") and not text.endswith("\n\n") and "\r" not in text


def test_export_text_without_flags(session, tmp_path):
    from helpers import xml_note, xml_score
    src = tmp_path / "one.musicxml"
    # E3 written sounds E2: only the open low string, so nothing is ambiguous.
    src.write_text(xml_score([xml_note("E", 3)]), encoding="utf-8")
    session.open_path(src)
    lines = session.export("text")[1].decode("utf-8").splitlines()
    assert lines[-1] == "No flags." and lines[-2] == ""


def test_text_header_shows_capo(session):
    session.open_path(STUDY)
    session.set_instrument({"capo": 2})
    lines = session.export("text")[1].decode("utf-8").splitlines()
    assert lines[1] == "guitar: E2 A2 D3 G3 B3 E4, capo 2"


def test_text_is_utf8(session):
    session.open_bytes("Canción.musicxml", STUDY.read_bytes())
    data = session.export("text")[1]
    assert data.decode("utf-8").splitlines()[0] == "Canción.musicxml"


def test_export_names_keep_unicode(session):
    session.open_bytes("Canción (1).musicxml", STUDY.read_bytes())
    assert session.export("text")[0] == "Canción (1).tab.txt"
    assert session.export("project")[0] == "Canción (1).tabproj"
    assert session.export("musicxml")[0] == "Canción (1).tab.musicxml"


def test_only_the_last_suffix_is_dropped(session):
    session.open_bytes("piece.tab.musicxml", STUDY.read_bytes())
    assert session.export("musicxml")[0] == "piece.tab.tab.musicxml"
    assert session.export("project")[0] == "piece.tab.tabproj"


def test_name_without_suffix_is_used_whole(session):
    session.open_path(STUDY, display_name="Etude")
    assert session.export("text")[0] == "Etude.tab.txt"
    assert session.export("project")[0] == "Etude.tabproj"


def test_unknown_format(session):
    session.open_path(STUDY)
    with pytest.raises(SessionError, match="Unknown export format: pdf"):
        session.export("pdf")


def test_export_does_not_change_the_session(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    before = state(session)
    for fmt in EXPORT_FORMATS:
        session.export(fmt)
    assert state(session) == before


# --- export_to ---

def test_export_to_writes_the_bytes(session, tmp_path):
    session.open_path(STUDY)
    dst = tmp_path / "out.txt"
    session.export_to("text", dst)
    assert dst.read_bytes() == session.export("text")[1]


def test_export_to_reports_os_errors(session, tmp_path):
    session.open_path(STUDY)
    dst = tmp_path / "no_such_dir" / "x.txt"
    with pytest.raises(SessionError, match="Could not save x.txt"):
        session.export_to("text", dst)
    assert not dst.parent.exists()      # nothing but the file is ever created


def test_export_to_needs_a_document(session, tmp_path):
    with pytest.raises(SessionError, match="Open a piece first."):
        session.export_to("text", tmp_path / "x.txt")
    assert not (tmp_path / "x.txt").exists()


def test_export_logs_one_info_line_each(session, tmp_path, caplog):
    session.open_path(STUDY)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tabapp"):
        session.export("text")
        session.export_to("project", tmp_path / "a.tabproj")
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["exported text as study.tab.txt", "exported project to a.tabproj"]
    assert all(r.levelno == logging.INFO for r in caplog.records)


# --- Projects ---

def test_project_round_trip_through_session(session, tmp_path):
    session.open_path(STUDY)
    session.set_instrument({"open_reach": 6})
    session.pin(0, 2, 5)
    dst = tmp_path / "Canción (1).tabproj"
    session.export_to("project", dst)
    other = Session()
    try:
        v = other.open_path(dst)
        assert v["document"]["kind"] == "project" and v["document"]["name"] == "study.musicxml"
        assert v["pins"] == {"0": [2, 5]} and v["instrument"]["open_reach"] == 6
        assert v["notices"] == []
        assert same_but_kind(other, session)
    finally:
        other.close()


def test_project_keeps_the_part(tmp_path):
    from helpers import TWO_PART_SCORE, xml_note
    src = tmp_path / "duet.musicxml"
    src.write_text(TWO_PART_SCORE.format(p1=xml_note("E", 5), p2=xml_note("E", 3)), encoding="utf-8")
    a, b = Session(), Session()
    try:
        a.open_path(src)
        a.set_instrument({"part": 1})
        dst = saved_project(a, tmp_path)
        v = b.open_path(dst)
        assert v["document"]["part"] == 1 and same_but_kind(b, a)
    finally:
        a.close()
        b.close()


def test_project_stores_the_normalised_source(session, tmp_path):
    session.open_path(STUDY)
    dst = saved_project(session, tmp_path)
    doc = json.loads(dst.read_text(encoding="utf-8"))
    assert doc["musicxml"].startswith("<?xml") and "<score-partwise" in doc["musicxml"]
    assert doc["name"] == "study.musicxml" and doc["pins"] == {}


def test_project_with_stale_pin_opens(session, tmp_path):
    session.open_path(STUDY)
    dst = saved_project(session, tmp_path)
    edit_project(dst, pins={"0": [1, 3], "999": [1, 0]})
    other = Session()
    try:
        v = other.open_path(dst)
        assert v["pins"] == {}
        assert v["notices"] == ["Removed 2 pins that no longer fit."]
    finally:
        other.close()


def test_project_instrument_becomes_the_sessions_and_is_saved(session, tmp_path):
    session.open_path(STUDY)
    session.set_instrument({"capo": 3})
    dst = saved_project(session, tmp_path)
    other = Session()
    try:
        other.open_path(STUDY)
        v = other.open_path(dst)
        assert v["instrument"]["capo"] == 3
        saved = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
        assert saved["instrument"]["capo"] == 3
        assert other.set_instrument({})["instrument"]["capo"] == 3
    finally:
        other.close()


@pytest.mark.parametrize("make", [
    lambda p: p.write_text("nope", encoding="utf-8"),
    lambda p: edit_project(p, version=2),
    lambda p: edit_project(p, musicxml="<not xml"),
    lambda p: edit_project(p, part=5),
    lambda p: edit_project(p, instrument={"preset": "banjo-9000"}),
    lambda p: edit_project(p, instrument={"preset": None, "tuning": "H9"}),
])
def test_bad_project_changes_nothing(session, tmp_path, make):
    session.open_path(STUDY)
    session.set_instrument({"open_reach": 6})
    session.pin(0, 2, 5)
    good = saved_project(session, tmp_path, "good.tabproj")
    bad = tmp_path / "bad.tabproj"
    bad.write_bytes(good.read_bytes())
    make(bad)
    before = state(session)
    settings_before = (data_dir() / "settings.json").read_bytes()
    with pytest.raises(SessionError, match=r"^Cannot open bad\.tabproj: "):
        session.open_path(bad)
    assert state(session) == before
    assert (data_dir() / "settings.json").read_bytes() == settings_before
    assert session.view()["notices"] == []


def test_project_error_messages(session, tmp_path):
    bad = tmp_path / "bad.tabproj"
    bad.write_text("nope", encoding="utf-8")
    with pytest.raises(SessionError) as e:
        session.open_path(bad)
    assert str(e.value) == "Cannot open bad.tabproj: not a Tab Solver project file."
    edit = tmp_path / "new.tabproj"
    save_project(edit, ProjectData("a.musicxml", "<x/>", InstrumentConfig(), 0, {}))
    edit_project(edit, version=2)
    with pytest.raises(SessionError) as e:
        session.open_path(edit)
    assert str(e.value) == "Cannot open new.tabproj: made by a newer version of Tab Solver."


def test_missing_project_file(session, tmp_path):
    with pytest.raises(SessionError) as e:
        session.open_path(tmp_path / "gone.tabproj")
    assert str(e.value) == "Cannot open gone.tabproj: the file does not exist."


def test_project_uploaded_as_bytes(session, tmp_path):
    session.open_path(STUDY)
    name, data = session.export("project")
    other = Session()
    try:
        v = other.open_bytes(name, data)
        assert v["document"]["kind"] == "project"
    finally:
        other.close()


def test_empty_document_name_gets_a_stem(session):
    session.open_path(STUDY, display_name="")
    assert session.export("text")[0] == "untitled.tab.txt"
    assert session.export("musicxml")[0] == "untitled.tab.musicxml"
    assert session.export("project")[0] == "untitled.tabproj"


@pytest.mark.parametrize("spot", [[99, 500], [0, 0], [999, 999]])
# Negative or > 999 values are rejected by load_project (see test_project.py); these are valid but stale.
def test_project_with_extreme_pins_drops_them(session, tmp_path, spot):
    session.open_path(STUDY)
    dst = saved_project(session, tmp_path)
    edit_project(dst, pins={"0": spot, "5": spot})
    other = Session()
    try:
        v = other.open_path(dst)
        assert v["pins"] == {} and v["notices"] == ["Removed 2 pins that no longer fit."]
    finally:
        other.close()


def test_project_keeps_line_endings_of_the_source(tmp_path):
    src = tmp_path / "crlf.musicxml"
    text = STUDY.read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    src.write_bytes(text.encode("utf-8"))
    s = Session()
    try:
        s.open_path(src)
        stored = (s._work_dir / "source.musicxml").read_bytes().decode("utf-8")
        dst = saved_project(s, tmp_path)
        assert json.loads(dst.read_bytes().decode("utf-8"))["musicxml"] == stored
    finally:
        s.close()


def _linked_score():
    """Notation on staff 1 and the same four notes again on a TAB staff 2, as MuseScore writes it."""
    from helpers import xml_note, xml_score, xml_tab
    attrs = ('<divisions>1</divisions><staves>2</staves>'
             '<clef number="1"><sign>G</sign><line>2</line></clef>'
             '<clef number="2"><sign>TAB</sign><line>5</line></clef>'
             '<staff-details number="2"><staff-lines>6</staff-lines></staff-details>')
    upper = "".join(xml_note(s, 4, staff=1) for s in "EFGA")
    lower = "".join(xml_tab(xml_note(s, 4, staff=2, voice=5), 2, f)
                    for s, f in zip("EFGA", (5, 6, 8, 10)))
    return xml_score([upper + "<backup><duration>4</duration></backup>" + lower], attributes=attrs)


LINKED = _linked_score()
PINS_GONE = "The pins of this project were cleared, because it was saved before Tab Solver read its tab staff."


def test_a_project_saved_with_a_tab_staff_loses_its_pins_with_a_notice(session, tmp_path):
    dst = tmp_path / "linked.tabproj"
    # Note 0 is the written E (sounding E3); string 4 fret 2 fits it, so only the new rule removes the pin.
    save_project(dst, ProjectData("linked.musicxml", LINKED, InstrumentConfig(), 0, {0: (4, 2)}))
    v = session.open_path(dst)
    assert v["pins"] == {} and v["notices"] == [PINS_GONE]


def test_such_a_project_without_pins_opens_without_a_notice(session, tmp_path):
    dst = tmp_path / "linked_plain.tabproj"
    save_project(dst, ProjectData("linked.musicxml", LINKED, InstrumentConfig(), 0, {}))
    assert session.open_path(dst)["notices"] == []


def _voice_and_linked_guitar():
    """Part 0 a Voice with no tab staff; part 1 a Guitar with a linked tab staff."""
    one = LINKED
    start = one.index('<part id="P1">')
    guitar = one[start:one.index("</part>") + len("</part>")].replace('id="P1"', 'id="P2"')
    from helpers import xml_note
    voice = ('<part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes>'
             + "".join(xml_note(s, 4) for s in "CDEF") + "</measure></part>")
    part_list = ('<part-list><score-part id="P1"><part-name>Voice</part-name></score-part>'
                 '<score-part id="P2"><part-name>Guitar</part-name></score-part></part-list>')
    head = one[:one.index("<part-list>")]
    return head + part_list + voice + guitar + "</score-partwise>"


TWO_PARTS = _voice_and_linked_guitar()


def test_a_project_on_a_part_without_a_tab_staff_keeps_its_pins(session, tmp_path):
    dst = tmp_path / "voice_part.tabproj"
    # Note 0 is the written C4 (sounding C3); string 6 fret 8 fits it. Part 0's ids are the same
    # before and after the fold of part 1, so the pin still means that note.
    save_project(dst, ProjectData("two.musicxml", TWO_PARTS, InstrumentConfig(), 0, {0: (6, 8)}))
    v = session.open_path(dst)
    assert v["document"]["part"] == 0
    assert v["pins"] == {"0": [6, 8]} and v["notices"] == []


def test_a_project_on_the_part_with_the_tab_staff_loses_its_pins(session, tmp_path):
    dst = tmp_path / "guitar_part.tabproj"
    save_project(dst, ProjectData("two.musicxml", TWO_PARTS, InstrumentConfig(), 1, {0: (4, 2)}))
    v = session.open_path(dst)
    assert v["document"]["part"] == 1
    assert v["pins"] == {} and v["notices"] == [PINS_GONE]


def test_a_bar_whose_time_unit_changes_cannot_be_exported_as_musicxml(session, tmp_path):
    from helpers import xml_note, xml_score
    src = tmp_path / "divisions.musicxml"
    bar = xml_note("C", 4) + "<attributes><divisions>2</divisions></attributes>" + xml_note("D", 4, dur=2)
    src.write_text(xml_score([bar]), encoding="utf-8")
    session.open_path(src)
    before = state(session)
    with pytest.raises(SessionError) as e:
        session.export("musicxml")
    assert str(e.value) == ("Could not export divisions.musicxml: the time unit changes inside bar 1; "
                            "a tab staff cannot be added.")
    assert state(session) == before
    assert session.export("text")[0] == "divisions.tab.txt"
    assert session.pin(0, 6, 8)["pins"] == {"0": [6, 8]}  # written C4 sounds C3
