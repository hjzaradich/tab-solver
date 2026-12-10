import io
import json
import logging
import threading
import zipfile
from pathlib import Path

import pytest
from helpers import TWO_PART_SCORE, mxl_bytes as patched_mxl, xml_note, xml_score

from tabapp.instrument_config import preset_list
from tabapp.session import Session, SessionError
from tabapp.settings import Settings, data_dir

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
VIEW_KEYS = {"app", "document", "instrument", "presets", "score", "pins", "notices", "scan", "scanner",
             "display", "edits", "focus_note", "focus_only", "external"}

@pytest.fixture
def session():
    s = Session()
    yield s
    s.close()


@pytest.fixture
def two_parts(tmp_path):
    # Written an octave up, as guitar music is: E5 sounds E4, E3 sounds E2.
    p = tmp_path / "duet.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("E", 5), p2=xml_note("E", 3)), encoding="utf-8")
    return p


def mxl_bytes(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/container.xml",
                   '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
        z.writestr("score.xml", text)
    return buf.getvalue()


def first_note(v):
    return v["score"]["moments"][0]["notes"][0]


def settings_bytes():
    path = data_dir() / "settings.json"
    return path.read_bytes() if path.exists() else None


def state(v):
    """Everything in a view except the one-shot notices and the solve timing."""
    v = json.loads(json.dumps(v))
    v.pop("notices")
    if v["score"]:
        v["score"]["stats"].pop("solve_ms")
    return v


# --- The empty session ---

def test_empty_session_view(session, monkeypatch):
    # Whether Audiveris is installed depends on the machine; pretend it is not.
    monkeypatch.setattr("tabapp.session.find_audiveris", lambda configured="": None)
    v = session.view()
    assert set(v) == VIEW_KEYS
    assert v["document"] is None and v["score"] is None
    assert v["instrument"]["preset"] == "guitar" and v["instrument"]["string_count"] == 6
    assert [p["id"] for p in v["presets"]][0] == "guitar"
    assert v["presets"] == preset_list()
    assert v["app"] == {"version": "0.1.0"}
    assert v["pins"] == {} and v["notices"] == []
    assert v["scan"] == {"state": "idle", "message": "", "file": ""}
    assert v["scanner"]["engine"] == "auto" and v["scanner"]["found"] is False
    assert [(p["id"], p["found"], p["path"]) for p in v["scanner"]["programs"]] == [
        ("homr", False, ""), ("audiveris", False, "")]
    assert v["display"] == {"show_notation": False}
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": False, "locked": False, "locked_reason": None}
    assert v["focus_note"] is None and v["focus_only"] is False


def test_instrument_view(session):
    inst = session.view()["instrument"]
    assert inst == {"preset": "guitar", "tuning": "E2 A2 D3 G3 B3 E4", "frets": 19, "capo": 0,
                    "open_reach": 5, "barre_reach": 4, "octave_shift": None,
                    "name": "guitar", "tuning_text": "E2 A2 D3 G3 B3 E4", "string_count": 6}


def test_view_is_json_serialisable(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    v = session.view()
    assert json.loads(json.dumps(v)) == v


# --- Opening ---

def test_open_study(session):
    v = session.open_path(STUDY)
    assert v["document"] == {"name": "study.musicxml", "kind": "musicxml", "parts": v["document"]["parts"],
                             "part": 0, "has_original": False, "original_kind": None,
                             "revision": 1, "original_revision": None, "id": 1}
    assert v["document"]["parts"] == ["Guitar"]
    assert v["score"]["stats"]["notes"] == 15 and v["score"]["stats"]["placed"] == 15
    assert [f["message"] for f in v["score"]["flags"] if f["kind"] == "unplayable"] == [
        "F would have to be let go to play B"]
    solve_ms = v["score"]["stats"]["solve_ms"]
    assert isinstance(solve_ms, int) and solve_ms >= 0


def test_open_reads_from_a_plain_copy_in_the_work_dir(session):
    session.open_bytes("piece.mxl", mxl_bytes(STUDY.read_text(encoding="utf-8")))
    source = session._work_dir / "source.musicxml"
    assert source.read_bytes().startswith(b"<?xml")
    assert not zipfile.is_zipfile(source)


def test_open_path_accepts_xml_and_upper_case_suffixes(session, tmp_path):
    for name in ("a.xml", "B.MusicXML"):
        p = tmp_path / name
        p.write_bytes(STUDY.read_bytes())
        assert session.open_path(p)["document"]["name"] == name


def test_open_path_display_name(session):
    assert session.open_path(STUDY, "My piece")["document"]["name"] == "My piece"


def test_open_bytes_mxl_with_unicode_name(session):
    data = mxl_bytes(STUDY.read_text(encoding="utf-8"))
    v = session.open_bytes("Canción (1).mxl", data)
    assert v["document"]["name"] == "Canción (1).mxl"
    assert v["score"]["stats"]["notes"] == 15
    # No user-supplied text reaches the file system.
    assert [p.name for p in (session._work_dir / "upload").iterdir()] == ["upload.mxl"]


def test_open_bytes_unsupported_writes_nothing(session):
    with pytest.raises(SessionError, match=r"^Cannot open a\.docx: this file type is not supported\.$"):
        session.open_bytes("a.docx", b"x")
    assert not (session._work_dir / "upload").exists()


def test_open_clears_pins_selects_part_0_and_keeps_instrument(session, two_parts):
    session.set_instrument({"open_reach": 6})
    session.open_path(two_parts)
    session.set_instrument({"part": 1})
    session.pin(0, 6, 0)
    v = session.open_path(STUDY)
    assert v["pins"] == {} and v["document"]["part"] == 0
    assert v["instrument"]["open_reach"] == 6


def test_unreadable_file_keeps_previous_document(session, tmp_path):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    before = state(session.view())
    for name, data in [("notes.musicxml", b"hello"), ("x.mxl", b"not a zip"), ("t.musicxml", b"<score-timewise/>")]:
        with pytest.raises(SessionError, match="Cannot open"):
            session.open_bytes(name, data)
    with pytest.raises(SessionError, match="not supported"):
        session.open_bytes("a.docx", b"x")
    with pytest.raises(SessionError, match="does not exist"):
        session.open_path(tmp_path / "gone.musicxml")
    assert session.view()["document"]["name"] == "study.musicxml"
    assert state(session.view()) == before
    # The work copy is still the study, so a later re-read still works.
    assert session.set_instrument({"open_reach": 6})["score"]["stats"]["notes"] == 15


@pytest.mark.parametrize("name, data, message", [
    ("notes.musicxml", b"hello", "Cannot open notes.musicxml: not valid XML."),
    ("x.mxl", b"not a zip", "Cannot open x.mxl: not a valid compressed MusicXML file."),
    ("t.musicxml", b"<score-timewise/>",
     "Cannot open t.musicxml: score-timewise MusicXML is not supported; export as score-partwise."),
])
def test_open_error_messages(session, name, data, message):
    with pytest.raises(SessionError) as e:
        session.open_bytes(name, data)
    assert str(e.value) == message


def test_missing_file_message(session, tmp_path):
    with pytest.raises(SessionError) as e:
        session.open_path(tmp_path / "gone.musicxml")
    assert str(e.value) == "Cannot open gone.musicxml: the file does not exist."


def test_open_sample(session):
    v = session.open_sample()
    assert v["document"]["name"] == "Sample study.musicxml"
    assert v["score"]["stats"]["notes"] == 15


# --- Pins ---

def test_pin_and_unpin(session):
    session.open_path(STUDY)
    v = session.pin(0, 2, 5)
    assert v["pins"] == {"0": [2, 5]}
    n = first_note(v)
    assert (n["string"], n["fret"], n["pinned"]) == (2, 5, True)
    v = session.unpin(0)
    assert v["pins"] == {} and first_note(v)["pinned"] is False
    assert (first_note(v)["string"], first_note(v)["fret"]) == (1, 0)


def test_unpin_of_unpinned_note_is_not_an_error(session):
    session.open_path(STUDY)
    assert session.unpin(3)["pins"] == {}


def test_clear_pins(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    session.pin(1, 2, 8)
    assert session.view()["pins"] == {"0": [2, 5], "1": [2, 8]}
    v = session.clear_pins()
    assert v["pins"] == {} and first_note(v)["pinned"] is False


def test_unpin_and_clear_without_document(session):
    before = session.view()
    assert session.unpin(0) == before
    assert session.clear_pins() == before


def test_bad_pins(session):
    with pytest.raises(SessionError, match=r"^Open a piece first\.$"):
        session.pin(0, 1, 0)
    session.open_path(STUDY)
    with pytest.raises(SessionError, match=r"^That note is not in this piece\.$"):
        session.pin(999, 1, 0)
    with pytest.raises(SessionError, match=r"^That note cannot be played on string 1, fret 3\.$"):
        session.pin(0, 1, 3)


def test_failed_pin_changes_nothing(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    before = state(session.view())
    with pytest.raises(SessionError):
        session.pin(1, 1, 0)
    assert state(session.view()) == before


# --- Instrument ---

def test_instrument_change_drops_stale_pins(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)                       # E4 on string 2 fret 5
    v = session.set_instrument({"capo": 7})    # string 2 with capo 7 starts at F#4: the pin no longer exists
    assert v["pins"] == {} and v["notices"] == ["Removed 1 pin that no longer fits."]
    assert session.view()["notices"] == []     # one-shot


def test_instrument_change_drops_several_pins(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    session.pin(1, 1, 3)                       # G4 on string 1: gone with capo 7
    v = session.set_instrument({"capo": 7})
    assert v["pins"] == {} and v["notices"] == ["Removed 2 pins that no longer fit."]


def test_instrument_change_keeps_pins_that_fit(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    v = session.set_instrument({"open_reach": 6})
    assert v["pins"] == {"0": [2, 5]} and v["notices"] == []
    assert first_note(v)["pinned"] is True


def test_notices_are_one_shot(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    assert session.set_instrument({"capo": 7})["notices"] == ["Removed 1 pin that no longer fits."]
    assert session.set_instrument({"capo": 0})["notices"] == []
    assert session.pin(0, 2, 5)["notices"] == []
    assert session.view()["notices"] == []


def test_notice_is_returned_once_by_the_next_view(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    with session._lock:
        # A command's own result normally carries the notice; read it through view() instead.
        session._notices.append("Removed 1 pin that no longer fits.")
    assert session.view()["notices"] == ["Removed 1 pin that no longer fits."]
    assert session.view()["notices"] == []


def test_set_instrument_preset_resets_numbers(session):
    v = session.set_instrument({"preset": "bass-4"})
    assert (v["instrument"]["frets"], v["instrument"]["open_reach"], v["instrument"]["string_count"]) == (20, 4, 4)
    assert v["instrument"]["barre_reach"] == 3 and v["instrument"]["name"] == "bass-4"
    assert v["instrument"]["tuning_text"] == "E1 A1 D2 G2"


def test_set_instrument_preset_with_overrides(session):
    session.set_instrument({"capo": 2})
    v = session.set_instrument({"preset": "bass-4", "frets": 24})
    assert (v["instrument"]["frets"], v["instrument"]["open_reach"], v["instrument"]["capo"]) == (24, 4, 2)


def test_same_preset_keeps_numbers(session):
    session.set_instrument({"frets": 22})
    assert session.set_instrument({"preset": "guitar"})["instrument"]["frets"] == 22


def test_switch_to_custom_starts_from_the_instrument_on_screen(session):
    session.set_instrument({"preset": "guitar-drop-d"})
    v = session.set_instrument({"preset": None})
    inst = v["instrument"]
    assert inst["preset"] is None and inst["name"] == "custom"
    assert inst["tuning"] == "D2 A2 D3 G3 B3 E4" and inst["tuning_text"] == "D2 A2 D3 G3 B3 E4"
    v = session.set_instrument({"tuning": "C2 G2 D3 G3 B3 D4"})
    assert v["instrument"]["tuning_text"] == "C2 G2 D3 G3 B3 D4"


def test_switch_to_custom_with_a_tuning(session):
    v = session.set_instrument({"preset": None, "tuning": "G2 D3 G3 B3 D4"})
    assert v["instrument"]["string_count"] == 5


_TUNING_HINT = "Write the tuning low string first, like E2 A2 D3 G3 B3 E4."


@pytest.mark.parametrize("data, message", [
    # Item F: every message is a sentence for the player.
    ({"capo": 99}, "Capo must be a whole number from 0 to 18."),
    ({"capo": -1}, "Capo must be a whole number from 0 to 18."),
    ({"capo": 1.5}, "Capo must be a whole number from 0 to 18."),
    ({"frets": 12, "capo": 12}, "Capo must be a whole number from 0 to 11."),
    ({"frets": "x"}, "Frets must be a whole number from 1 to 36."),
    ({"frets": 0}, "Frets must be a whole number from 1 to 36."),
    ({"frets": 37}, "Frets must be a whole number from 1 to 36."),
    ({"open_reach": 1}, "Reach, open hand must be a whole number from 2 to 12."),
    ({"open_reach": 13}, "Reach, open hand must be a whole number from 2 to 12."),
    ({"barre_reach": 1}, "Reach, with barre must be a whole number from 2 to 12."),
    ({"barre_reach": True}, "Reach, with barre must be a whole number from 2 to 12."),
    ({"octave_shift": 9}, "Octave must be a whole number from -3 to 3."),
    ({"octave_shift": "auto"}, "Octave must be a whole number from -3 to 3."),
    ({"preset": "banjo"}, "Unknown instrument: banjo"),
    ({"preset": None, "tuning": "X9"}, f'"X9" is not a note name. {_TUNING_HINT}'),
    ({"preset": None, "tuning": "E2 A2 D3 G3 B3 H4"}, f'"H4" is not a note name. {_TUNING_HINT}'),
    ({"preset": None, "tuning": "   "}, "The tuning needs at least one string."),
    ({"preset": None, "tuning": " ".join(["E2"] * 13)}, "A tuning can have at most 12 strings."),
])
def test_set_instrument_rejects_bad_values(session, data, message):
    session.open_path(STUDY)
    before, saved = state(session.view()), settings_bytes()
    with pytest.raises(SessionError) as e:
        session.set_instrument(data)
    assert str(e.value) == message
    assert session.view()["instrument"]["capo"] == 0
    assert session.view()["instrument"]["preset"] == "guitar"
    assert state(session.view()) == before and settings_bytes() == saved


def test_failed_set_instrument_changes_nothing(session):
    session.set_instrument({"open_reach": 6})
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    before, saved = state(session.view()), settings_bytes()
    for data in ({"capo": 99}, {"preset": "banjo", "capo": 3}, {"part": 5}, {"capo": 3, "part": 2}):
        with pytest.raises(SessionError):
            session.set_instrument(data)
    assert state(session.view()) == before
    assert settings_bytes() == saved


def test_instrument_is_remembered(tmp_path):
    s = Session()
    s.set_instrument({"preset": "bass-5"})
    s.close()
    assert json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))["instrument"]["preset"] == "bass-5"
    s2 = Session()
    try:
        assert s2.view()["instrument"]["preset"] == "bass-5"
    finally:
        s2.close()


def test_session_uses_given_settings(tmp_path):
    settings = Settings(instrument={"preset": "bass-4", "frets": 20, "open_reach": 4, "barre_reach": 3})
    s = Session(settings, work_dir=tmp_path / "work")
    try:
        assert s.view()["instrument"]["name"] == "bass-4"
        assert s._work_dir == tmp_path / "work"
        s.set_instrument({"capo": 1})
        assert settings.instrument["capo"] == 1
        assert Settings.load().instrument["capo"] == 1
    finally:
        s.close()


@pytest.mark.parametrize("saved", [{"preset": "banjo"}, {"capo": "x"}, {"capo": 50}])
def test_unusable_saved_instrument_falls_back_to_default(saved):
    s = Session(Settings(instrument=saved))
    try:
        inst = s.view()["instrument"]
        assert (inst["preset"], inst["capo"], inst["frets"]) == ("guitar", 0, 19)
    finally:
        s.close()


def test_octave_shift_override(session):
    v = session.open_path(STUDY)
    assert first_note(v)["name"] == "E4"       # auto: guitar reads an octave down
    v = session.set_instrument({"octave_shift": 0})
    assert first_note(v)["name"] == "E5"
    v = session.set_instrument({"octave_shift": None})
    assert first_note(v)["name"] == "E4"


def test_changing_part_rereads_and_clears_pins(session, two_parts):
    v = session.open_path(two_parts)
    assert v["document"]["parts"] == ["Melody", "Bass"]
    session.pin(0, 2, 5)
    v = session.set_instrument({"part": 1})
    assert v["document"]["part"] == 1 and v["pins"] == {}
    assert first_note(v)["name"] == "E2"
    with pytest.raises(SessionError, match=r"^This file has no part 5\.$"):
        session.set_instrument({"part": 5})


def test_part_change_reports_dropped_pins(session, two_parts):
    session.open_path(two_parts)
    session.pin(0, 2, 5)
    v = session.set_instrument({"part": 1})
    assert v["notices"] == ["Removed 1 pin that no longer fits."]


def test_part_without_document(session):
    with pytest.raises(SessionError, match=r"^This file has no part 1\.$"):
        session.set_instrument({"part": 1})


# --- Logging, threads, cleanup ---

def test_commands_are_logged(session, caplog):
    caplog.set_level(logging.INFO, logger="tabapp")
    session.open_path(STUDY)
    session.set_instrument({"open_reach": 6})
    session.pin(0, 2, 5)
    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert messages[0].startswith("opened study.musicxml: 15 notes, 1 flags, solved in ")
    assert messages[0].endswith(" ms")
    assert "instrument changed" in messages and "pinned note 0" in messages


def test_wrapped_errors_are_logged_with_traceback(session, caplog):
    caplog.set_level(logging.INFO, logger="tabapp")
    with pytest.raises(SessionError):
        session.open_bytes("notes.musicxml", b"hello")
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].exc_info is not None


def test_two_threads_issuing_commands(session):
    session.open_path(STUDY)
    unexpected = []

    def pins():
        for _ in range(15):
            try:
                session.pin(0, 2, 5)
                session.unpin(0)
            except SessionError:
                pass            # the other thread may have moved the capo
            except Exception as e:  # pragma: no cover - the failure being tested for
                unexpected.append(e)

    def capo():
        for i in range(15):
            try:
                session.set_instrument({"capo": i % 2})
                session.view()
            except Exception as e:  # pragma: no cover
                unexpected.append(e)

    threads = [threading.Thread(target=pins), threading.Thread(target=capo)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert unexpected == []
    v = session.view()
    assert v["score"]["stats"]["notes"] == 15 and v["instrument"]["capo"] == 0
    assert v["pins"] in ({}, {"0": [2, 5]})


def test_close_removes_work_dir(tmp_path):
    s = Session()
    d = s._work_dir
    assert d.exists() and d.parent == tmp_path / "temp" and d.name.startswith("tabsolver-")
    s.close()
    assert not d.exists()


def test_close_after_open_and_twice(tmp_path):
    s = Session()
    s.open_bytes("piece.mxl", mxl_bytes(STUDY.read_text(encoding="utf-8")))
    d = s._work_dir
    s.close()
    s.close()
    assert not d.exists()


# --- Fix round 1: remaining unreadable files and input checks ---

STUDY_TEXT = STUDY.read_text(encoding="utf-8")


@pytest.mark.parametrize("name, data", [
    ("deflate64.mxl", patched_mxl(STUDY_TEXT, method=9)),
    ("locked.mxl", patched_mxl(STUDY_TEXT, encrypted=True)),
])
def test_unreadable_zip_members_are_session_errors(session, caplog, name, data):
    session.open_path(STUDY)
    before = state(session.view())
    with pytest.raises(SessionError) as e:
        session.open_bytes(name, data)
    assert str(e.value) == f"Cannot open {name}: not a valid compressed MusicXML file."
    assert any(r.levelno == logging.ERROR and r.exc_info for r in caplog.records)
    assert state(session.view()) == before


def test_unknown_encoding_is_a_session_error(session):
    data = STUDY_TEXT.replace('encoding="UTF-8"', 'encoding="x-nonexistent"').encode()
    with pytest.raises(SessionError) as e:
        session.open_bytes("odd.musicxml", data)
    assert str(e.value) == "Cannot open odd.musicxml: the file's text encoding is not supported."


def test_unexpected_reader_error_is_a_session_error(session, monkeypatch, caplog):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    before = state(session.view())

    def broken(*args, **kwargs):
        raise RuntimeError("reader bug")

    monkeypatch.setattr("tabapp.session.read_part", broken)
    caplog.set_level(logging.INFO, logger="tabapp")
    with pytest.raises(SessionError) as e:
        session.open_path(STUDY, "other.musicxml")
    assert str(e.value) == "Cannot open other.musicxml: the file could not be read."
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].exc_info[0] is RuntimeError
    assert state(session.view()) == before
    assert not (session._work_dir / "incoming.musicxml").exists()


def test_failed_part_switch_names_the_part(session, tmp_path):
    bad = "<note><pitch><step>H</step><octave>3</octave></pitch><duration>1</duration></note>"
    p = tmp_path / "duet.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("E", 5), p2=bad), encoding="utf-8")
    session.open_path(p)
    session.pin(0, 2, 5)
    before = state(session.view())
    with pytest.raises(SessionError) as e:
        session.set_instrument({"part": 1})
    assert str(e.value) == "Cannot read part 2 of duet.musicxml: a note has no usable pitch."
    assert state(session.view()) == before


@pytest.mark.parametrize("args", [(True, 2, 5), (0, True, 5), (0, 2, 5.0), (0, "2", 5),
                                  (1.0, 2, 5), ("0", 2, 5)])
def test_pin_requires_integers(session, args):
    session.open_path(STUDY)
    before = state(session.view())
    with pytest.raises(SessionError, match=r"^That note cannot be pinned there\.$"):
        session.pin(*args)
    assert state(session.view()) == before


@pytest.mark.parametrize("note_id", [True, 1.0, "1"])
def test_unpin_requires_an_integer(session, note_id):
    session.open_path(STUDY)
    session.pin(1, 2, 8)
    with pytest.raises(SessionError, match=r"^That note cannot be pinned there\.$"):
        session.unpin(note_id)
    assert session.view()["pins"] == {"1": [2, 8]}


def test_score_without_parts(session):
    data = b'<?xml version="1.0" encoding="UTF-8"?><score-partwise><part-list/></score-partwise>'
    with pytest.raises(SessionError) as e:
        session.open_bytes("x.musicxml", data)
    assert str(e.value) == "Cannot open x.musicxml: the file has no parts."


# --- final fix wave ---

def _spots(v):
    return [(n["id"], n["name"], n["string"], n["fret"])
            for m in v["score"]["moments"] for n in m["notes"]]


def test_custom_tuning_reads_like_the_guitar_preset(session):
    # Item A: a custom tuning is assumed to be guitar-family, written an octave up.
    guitar = session.open_path(STUDY)
    custom = session.set_instrument({"preset": None, "tuning": "E2 A2 D3 G3 B3 E4"})
    assert custom["instrument"]["name"] == "custom"
    assert first_note(custom)["name"] == "E4"
    assert _spots(custom) == _spots(guitar)
    assert custom["score"]["flags"] == guitar["score"]["flags"]


def test_custom_tuning_with_octave_as_written(session):
    session.open_path(STUDY)
    v = session.set_instrument({"preset": None, "tuning": "E2 A2 D3 G3 B3 E4", "octave_shift": 0})
    assert first_note(v)["name"] == "E5"


def test_custom_tuning_accepts_lower_case_names(session):
    # Item D, through the app.
    v = session.set_instrument({"preset": None, "tuning": "e2 a2 d3 g3 b3 e4"})
    assert v["instrument"]["tuning_text"] == "E2 A2 D3 G3 B3 E4"


# --- The sheet music (notation) ---

def test_open_reads_the_notation(session):
    v = session.open_path(STUDY)
    assert v["score"]["notation"]["clef"]["label"] == "Treble clef"
    assert any(m["extra"] for m in v["score"]["moments"])
    assert first_note(v)["notation"]["position"] == 7


def test_notation_shows_the_file_as_written_whatever_the_octave(session):
    session.open_path(STUDY)
    v = session.set_instrument({"octave_shift": 0})
    assert first_note(v)["name"] == "E5" and first_note(v)["notation"]["position"] == 7
    v = session.set_instrument({"octave_shift": -2})
    assert first_note(v)["notation"]["position"] == 7


def test_octave_change_does_not_reread_the_notation(session, monkeypatch):
    session.open_path(STUDY)

    def refuse(*args, **kwargs):
        raise AssertionError("the notation was read again")

    monkeypatch.setattr("tabsolver.musicxml.PartReading.notation", refuse)
    assert session.set_instrument({"octave_shift": 0})["score"]["notation"] is not None


def test_part_change_reads_that_parts_notation(session, two_parts):
    v = session.open_path(two_parts)
    assert first_note(v)["notation"]["position"] == 7          # E5 on a treble staff
    v = session.set_instrument({"part": 1})
    assert first_note(v)["notation"]["position"] == -7         # E3


def test_unreadable_notation_still_opens_the_tab(session, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise ValueError("notation bug")

    monkeypatch.setattr("tabsolver.musicxml.PartReading.notation", broken)
    caplog.set_level(logging.INFO, logger="tabapp")
    v = session.open_path(STUDY)
    assert v["score"]["stats"]["notes"] == 15 and v["score"]["notation"] is None
    assert not any(m["extra"] for m in v["score"]["moments"])
    assert any("sheet music" in r.getMessage() and r.exc_info for r in caplog.records)


def test_unexpected_notation_error_still_opens_the_tab(session, monkeypatch):
    monkeypatch.setattr("tabapp.session.build_notation", lambda notation: 1 / 0)
    assert session.open_path(STUDY)["score"]["notation"] is None


def test_set_display(session):
    v = session.set_display({"show_notation": True})
    assert v["display"] == {"show_notation": True}
    assert json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))["show_notation"] is True
    assert session.set_display({"show_notation": False})["display"] == {"show_notation": False}


def test_display_is_remembered_across_sessions():
    s = Session()
    try:
        s.set_display({"show_notation": True})
    finally:
        s.close()
    s2 = Session()
    try:
        assert s2.view()["display"] == {"show_notation": True}
    finally:
        s2.close()


@pytest.mark.parametrize("data", [{}, {"show_notation": 1}, {"show_notation": "yes"},
                                  {"show_notation": None}, {"show_notation": True, "other": 1},
                                  {"other": True}, [], "show_notation"])
def test_set_display_rejects_anything_else(session, data):
    before, saved = state(session.view()), settings_bytes()
    with pytest.raises(SessionError, match=r"^That display setting is not valid\.$"):
        session.set_display(data)
    assert state(session.view()) == before and settings_bytes() == saved


def test_set_display_with_a_document_keeps_it(session):
    session.open_path(STUDY)
    session.pin(0, 2, 5)
    v = session.set_display({"show_notation": True})
    assert v["pins"] == {"0": [2, 5]} and v["document"]["name"] == "study.musicxml"



def test_a_failing_notation_merge_still_shows_the_tab(session, monkeypatch, caplog):
    import tabapp.session as session_module

    real = session_module.build_score_view

    def merge_fails(score, solution, inst, pins, notation=None, **more):
        if notation is not None:
            raise RuntimeError("merge bug")
        return real(score, solution, inst, pins, notation, **more)

    monkeypatch.setattr(session_module, "build_score_view", merge_fails)
    caplog.set_level(logging.INFO, logger="tabapp")
    v = session.open_path(STUDY)
    assert v["score"]["stats"]["notes"] == 15 and v["score"]["notation"] is None
    assert all(m["extra"] is False and n["notation"] is None for m in v["score"]["moments"] for n in m["notes"])
    session.view()
    session.pin(0, 2, 5)
    logged = [r for r in caplog.records if "sheet music" in r.getMessage() and r.exc_info]
    assert len(logged) == 1        # once per document, not on every view
    session.open_path(STUDY)
    logged = [r for r in caplog.records if "sheet music" in r.getMessage() and r.exc_info]
    assert len(logged) == 2
