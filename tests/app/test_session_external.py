"""The "Edit in MuseScore" hand-off in ``Session``, with a fake MuseScore (``fake_musescore.py``)."""

import json
import re
import logging
import os
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from tabapp import musescore
from tabapp.musescore import MUSESCORE_URL
from tabapp.session import Session, SessionError
from tabapp.settings import Settings
from tabsolver.musicxml_edit import delete_note

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
FAKE = [sys.executable, str(Path(__file__).with_name("fake_musescore.py"))]
NOT_FOUND = ("Editing in MuseScore needs the free program MuseScore Studio, which was not found on this "
             "computer. Install it, then try again.")
NOT_EDITING = "Nothing is being edited in MuseScore."
NO_CHANGES = "No saved changes were found. In MuseScore press Ctrl+S, then try again."
LOADED = "Loaded your changes from MuseScore."
LOADED_PINS = LOADED + " Pins were cleared because the notes may have changed."
OPEN_MESSAGE = "Editing in MuseScore. Save there with Ctrl+S, then load your changes here."

# How the fake converter behaves for the next conversion: "ok", "fail" or "slow".
mode = {"convert": "ok"}


def fake_convert_command(exe, src, dst):
    if mode["convert"] == "fail":
        return [sys.executable, "-c", "import sys; sys.exit(1)"]
    if mode["convert"] == "slow":
        return [sys.executable, "-c", "import time; time.sleep(30)"]
    return [*FAKE, "-o", str(dst), str(src)]


def fake_open_command(exe, file):
    return [*FAKE, str(file)]


@pytest.fixture
def windows(monkeypatch):
    """Every fake MuseScore window the session launches; all are killed after the test."""
    procs = []
    real = musescore.launch

    def recording(command):
        proc = real(command)
        procs.append(proc)
        return proc

    monkeypatch.setattr(musescore, "launch", recording)
    yield procs
    for proc in procs:
        proc.kill()
        proc.wait()


def make_session(**kw):
    return Session(settings=Settings(musescore_path=sys.executable),
                   musescore_convert_command=fake_convert_command,
                   musescore_open_command=fake_open_command, **kw)


@pytest.fixture
def session(windows):
    mode["convert"] = "ok"
    s = make_session()
    s.open_path(STUDY)
    yield s
    s.close()


def mscz(s):
    return s._external.mscz


def save_in_musescore(path, musicxml: bytes):
    """What the player's Ctrl+S does, as far as the app can tell: new content, a newer time."""
    before = path.stat().st_mtime_ns
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("score.musicxml", musicxml)
    os.utime(path, ns=(before + 2_000_000_000, before + 2_000_000_000))


def study_without_note(tmp_path, note_id=2):
    out = tmp_path / "edited.musicxml"
    delete_note(STUDY, out, note_id=note_id)
    return out.read_bytes()


def pitches(v):
    return [n["name"] for m in v["score"]["moments"] for n in m["notes"]]


def state(v):
    v = json.loads(json.dumps(v))
    for key in ("notices", "edits", "focus_note", "external"):
        v.pop(key)
    v["document"].pop("revision")
    v["score"]["stats"].pop("solve_ms")
    return v


# --- starting ---

def test_idle_view(session):
    v = session.view()
    assert v["external"] == {"state": "idle", "changed": False, "message": "", "program": "MuseScore",
                             "found": True, "path": sys.executable, "download_url": MUSESCORE_URL}
    assert session.external_status() == {"state": "idle", "changed": False, "message": ""}


def test_start_converts_and_opens_the_window(session, windows, caplog):
    with caplog.at_level(logging.INFO, logger="tabapp"):
        v = session.start_external_edit()
    assert v["external"]["state"] == "open" and v["external"]["changed"] is False
    assert v["external"]["message"] == OPEN_MESSAGE
    file = mscz(session)
    assert file.name == "Tab Solver edit.mscz" and file.parent.name == "musescore-1"
    assert file.parent.parent == session._work_dir and zipfile.is_zipfile(file)
    assert len(windows) == 1 and windows[0].poll() is None
    assert session.external_status() == {"state": "open", "changed": False, "message": OPEN_MESSAGE}
    assert any(f"process {windows[0].pid}" in r.getMessage() for r in caplog.records)


def test_start_needs_a_document(windows):
    s = make_session()
    try:
        with pytest.raises(SessionError, match="^Open a piece first.$"):
            s.start_external_edit()
        assert windows == []
    finally:
        s.close()


def test_start_without_musescore(session, windows, monkeypatch):
    monkeypatch.setattr("tabapp.session.find_musescore", lambda configured="": None)
    with pytest.raises(SessionError) as e:
        session.start_external_edit()
    assert str(e.value) == NOT_FOUND
    assert session.view()["external"]["found"] is False and windows == []


def test_start_twice_is_one_hand_off(session, windows):
    session.start_external_edit()
    file = mscz(session)
    v = session.start_external_edit()
    assert v["external"]["state"] == "open" and mscz(session) == file and len(windows) == 1


def test_failed_conversion_goes_back_to_idle(session, windows):
    mode["convert"] = "fail"
    with pytest.raises(SessionError, match="^MuseScore could not convert the piece.$"):
        session.start_external_edit()
    assert session.external_status()["state"] == "idle" and windows == []


def test_failed_launch_goes_back_to_idle(session, windows, tmp_path):
    session._musescore_open_command = lambda exe, f: [str(tmp_path / "nope.exe"), str(f)]
    with pytest.raises(SessionError, match="^MuseScore could not be started: "):
        session.start_external_edit()
    assert session.external_status()["state"] == "idle"


def test_state_is_starting_while_converting(session, windows):
    mode["convert"] = "slow"
    errors = []

    def start():
        try:
            session.start_external_edit()
        except SessionError as e:
            errors.append(str(e))

    t = threading.Thread(target=start)
    t.start()
    try:
        deadline = time.monotonic() + 10
        while session.external_status()["state"] != "starting" and time.monotonic() < deadline:
            time.sleep(0.05)
        assert session.external_status() == {"state": "starting", "changed": False,
                                             "message": "Opening the piece in MuseScore…"}
        # The lock is free meanwhile: other commands work.
        assert session.view()["document"]["name"] == "study.musicxml"
        assert session.start_external_edit()["external"]["state"] == "starting"  # not a second one
    finally:
        session.end_external_edit()  # the conversion is now pointless ...
        session.close()              # ... and close() stops it
        t.join(15)
    assert not t.is_alive() and windows == []


# --- noticing a save ---

def test_changed_follows_the_file(session, tmp_path):
    session.start_external_edit()
    assert session.external_status()["changed"] is False
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    assert session.external_status()["changed"] is True
    assert session.view()["external"]["changed"] is True
    assert session.external_status()["changed"] is True  # polling never consumes it


# --- loading ---

def test_load_replaces_the_music_with_one_undo_entry(session, tmp_path, caplog):
    before = session.view()
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    with caplog.at_level(logging.INFO, logger="tabapp"):
        v = session.load_external_edit()
    assert v["score"]["stats"]["notes"] == 14
    assert v["notices"] == [LOADED]
    assert v["edits"] == {"count": 1, "can_undo": True, "can_redo": False}
    assert v["document"]["revision"] == before["document"]["revision"] + 1
    assert v["document"]["name"] == "study.musicxml" and v["document"]["kind"] == "musicxml"
    assert v["external"]["state"] == "open" and v["external"]["changed"] is False
    assert (mscz(session).parent / "back-1.musicxml").is_file()
    assert any("MuseScore" in r.getMessage() and "load" in r.getMessage() for r in caplog.records)
    v = session.undo()
    assert state(v) == state(before)
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": True}
    v = session.redo()
    assert v["score"]["stats"]["notes"] == 14


def test_load_clears_pins_with_a_notice(session, tmp_path):
    session.pin(0, 2, 5)
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    v = session.load_external_edit()
    assert v["pins"] == {} and v["notices"] == [LOADED_PINS]
    v = session.undo()
    assert v["pins"] == {"0": [2, 5]}


def test_load_clears_redo(session, tmp_path):
    session.edit({"op": "key", "fifths": 1})
    session.undo()
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    assert session.load_external_edit()["edits"] == {"count": 1, "can_undo": True, "can_redo": False}


def test_load_twice_after_two_saves(session, tmp_path):
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path, 2))
    session.load_external_edit()
    with pytest.raises(SessionError, match=f"^{re.escape(NO_CHANGES)}$"):
        session.load_external_edit()
    save_in_musescore(mscz(session), STUDY.read_bytes())
    v = session.load_external_edit()
    assert v["score"]["stats"]["notes"] == 15 and v["edits"]["count"] == 2
    assert (mscz(session).parent / "back-2.musicxml").is_file()


def test_load_messages(session):
    with pytest.raises(SessionError) as e:
        session.load_external_edit()
    assert str(e.value) == NOT_EDITING
    session.start_external_edit()
    with pytest.raises(SessionError) as e:
        session.load_external_edit()
    assert str(e.value) == NO_CHANGES


def test_unreadable_result_changes_nothing(session, tmp_path):
    session.pin(0, 2, 5)
    session.start_external_edit()
    before = session.view()
    source = (session._work_dir / "source.musicxml").read_bytes()
    save_in_musescore(mscz(session), b"<not music")
    with pytest.raises(SessionError) as e:
        session.load_external_edit()
    assert str(e.value).startswith("MuseScore's result could not be read: ")
    after = session.view()
    assert state(after) == state(before) and after["edits"] == before["edits"]
    assert after["document"]["revision"] == before["document"]["revision"]
    assert (session._work_dir / "source.musicxml").read_bytes() == source
    assert after["external"]["changed"] is True  # still waiting to be loaded


def test_failed_back_conversion_changes_nothing(session, tmp_path):
    session.start_external_edit()
    before = state(session.view())
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    mode["convert"] = "fail"
    with pytest.raises(SessionError, match="^MuseScore could not convert the piece.$"):
        session.load_external_edit()
    assert state(session.view()) == before
    mode["convert"] = "ok"
    assert session.load_external_edit()["score"]["stats"]["notes"] == 14


# --- ending ---

def test_end_forgets_the_hand_off_and_leaves_musescore_alone(session, windows):
    session.start_external_edit()
    v = session.end_external_edit()
    assert v["external"]["state"] == "idle" and v["external"]["changed"] is False
    assert windows[0].poll() is None  # the window is the player's business
    with pytest.raises(SessionError, match=f"^{NOT_EDITING}$"):
        session.load_external_edit()
    assert session.end_external_edit()["external"]["state"] == "idle"  # harmless when idle


def test_opening_another_document_ends_it(session, windows):
    session.start_external_edit()
    v = session.open_path(STUDY)
    assert v["external"]["state"] == "idle"
    assert windows[0].poll() is None


def test_start_again_after_end_uses_a_new_folder(session, windows):
    session.start_external_edit()
    session.end_external_edit()
    session.start_external_edit()
    assert mscz(session).parent.name == "musescore-2" and len(windows) == 2


def test_close_with_a_hand_off_open_is_prompt(windows):
    s = make_session()
    s.open_path(STUDY)
    s.start_external_edit()
    start = time.monotonic()
    s.close()
    assert time.monotonic() - start < 5
    assert not s._work_dir.exists()
    assert windows[0].poll() is None  # never killed by the app
    with pytest.raises(SessionError):
        s.start_external_edit()


# --- the MuseScore location ---

def test_set_musescore_path(session, tmp_path):
    exe = tmp_path / "MuseScore4.exe"
    exe.write_bytes(b"")
    v = session.set_musescore_path(str(exe))
    assert v["external"]["path"] == str(exe) and v["external"]["found"] is True
    assert Settings.load().musescore_path == str(exe)
    with pytest.raises(SessionError, match="^That file does not exist.$"):
        session.set_musescore_path(str(tmp_path / "nope.exe"))
    assert session.set_musescore_path("")["external"]["path"] == ""
    assert Settings.load().musescore_path == ""


def test_load_with_a_stale_revision_is_refused(session):
    revision = session.view()["document"]["revision"]
    with pytest.raises(SessionError, match="^The piece changed. Try again.$"):
        session.load_external_edit(revision=revision + 1)
