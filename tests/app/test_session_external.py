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
from helpers import xml_note, xml_score, xml_tab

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

LOCKED = "The piece is open in MuseScore. Load your changes or click Done before correcting it here."
NOT_LOADED = "Changes saved in MuseScore were not loaded."
FEWER_PARTS = "MuseScore's file has fewer parts; showing part 1."

# How the fake converter behaves for the next conversion: "ok", "fail", "slow" (never
# finishes in time) or "delay" (succeeds after DELAY seconds).
mode = {"convert": "ok"}
DELAY = 2.0


def fake_convert_command(exe, src, dst):
    if mode["convert"] == "fail":
        return [sys.executable, "-c", "import sys; sys.exit(1)"]
    if mode["convert"] == "slow":
        return [sys.executable, "-c", "import time; time.sleep(30)"]
    if mode["convert"] == "delay":
        return [*FAKE, "--delay", str(DELAY), "-o", str(dst), str(src)]
    return [*FAKE, "-o", str(dst), str(src)]


def fake_open_command(exe, file):
    return [*FAKE, str(file)]


@pytest.fixture
def windows(monkeypatch):
    """The process ids of every fake MuseScore window the session launches (conftest kills them)."""
    pids = []
    real = musescore.launch

    def recording(command):
        pid = real(command)
        pids.append(pid)
        return pid

    monkeypatch.setattr(musescore, "launch", recording)
    return pids


def running(pid):
    """Whether the fake window with this process id still runs (the app never stops one)."""
    return any(p.pid == pid and p.poll() is None for p in musescore._LAUNCHED)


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
    assert v["external"] == {"state": "idle", "changed": False, "message": "", "done_label": "Done",
                             "starting_message": "Opening the piece in MuseScore…", "program": "MuseScore",
                             "found": True, "path": sys.executable, "download_url": MUSESCORE_URL}
    assert session.external_status() == {"state": "idle", "changed": False, "message": "",
                                         "done_label": "Done"}
    assert v["edits"]["locked"] is False and v["edits"]["locked_reason"] is None


def test_start_converts_and_opens_the_window(session, windows, caplog):
    with caplog.at_level(logging.INFO, logger="tabapp"):
        v = session.start_external_edit()
    assert v["external"]["state"] == "open" and v["external"]["changed"] is False
    assert v["external"]["message"] == OPEN_MESSAGE
    file = mscz(session)
    assert file.name == "Tab Solver edit.mscz" and file.parent.name == "musescore-1"
    assert file.parent.parent == session._work_dir and zipfile.is_zipfile(file)
    assert len(windows) == 1 and running(windows[0])
    assert session.external_status() == {"state": "open", "changed": False, "message": OPEN_MESSAGE,
                                         "done_label": "Done"}
    assert session._external.pid == windows[0]
    assert any(f"process {windows[0]}" in r.getMessage() for r in caplog.records)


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
                                             "message": "Opening the piece in MuseScore…",
                                             "done_label": "Done"}
        assert session.view()["edits"]["locked"] is True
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
    assert v["edits"] == {"count": 1, "can_undo": True, "can_redo": False, "locked": True,
                          "locked_reason": LOCKED}
    assert v["document"]["revision"] == before["document"]["revision"] + 1
    assert v["document"]["name"] == "study.musicxml" and v["document"]["kind"] == "musicxml"
    assert v["external"]["state"] == "open" and v["external"]["changed"] is False
    assert (mscz(session).parent / "back-1.musicxml").is_file()
    assert any("MuseScore" in r.getMessage() and "load" in r.getMessage() for r in caplog.records)
    v = session.end_external_edit()
    assert v["notices"] == [] and v["edits"]["locked"] is False
    v = session.undo()
    assert state(v) == state(before)
    assert v["edits"]["count"] == 0 and v["edits"]["can_redo"] is True
    v = session.redo()
    assert v["score"]["stats"]["notes"] == 14


def test_load_clears_pins_with_a_notice(session, tmp_path):
    session.pin(0, 2, 5)
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    v = session.load_external_edit()
    assert v["pins"] == {} and v["notices"] == [LOADED_PINS]
    session.end_external_edit()
    v = session.undo()
    assert v["pins"] == {"0": [2, 5]}


def test_load_clears_redo(session, tmp_path):
    session.edit({"op": "key", "fifths": 1})
    session.undo()
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    v = session.load_external_edit()["edits"]
    assert (v["count"], v["can_undo"], v["can_redo"]) == (1, True, False)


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
    assert running(windows[0])  # the window is the player's business
    with pytest.raises(SessionError, match=f"^{NOT_EDITING}$"):
        session.load_external_edit()
    assert session.end_external_edit()["external"]["state"] == "idle"  # harmless when idle


def test_opening_another_document_ends_it(session, windows):
    session.start_external_edit()
    v = session.open_path(STUDY)
    assert v["external"]["state"] == "idle"
    assert running(windows[0])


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
    assert running(windows[0])  # never killed by the app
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


# --- review round: unexpected failures, the lock, unloaded saves, interleavings ---

def test_unexpected_conversion_error_goes_back_to_idle(session, windows, monkeypatch, caplog):
    def broken(*a, **kw):
        raise RuntimeError("converter bug")
    monkeypatch.setattr(musescore, "convert", broken)
    with caplog.at_level(logging.ERROR, logger="tabapp"):
        with pytest.raises(SessionError, match="^MuseScore could not be opened.$"):
            session.start_external_edit()
    assert "converter bug" in caplog.text  # logged with its traceback
    assert session.external_status()["state"] == "idle"
    monkeypatch.undo()
    assert session.start_external_edit()["external"]["state"] == "open"


def test_unexpected_launch_error_goes_back_to_idle(session, windows, monkeypatch):
    def broken(command):
        raise RuntimeError("launch bug")
    monkeypatch.setattr(musescore, "launch", broken)
    with pytest.raises(SessionError, match="^MuseScore could not be opened.$"):
        session.start_external_edit()
    assert session.external_status()["state"] == "idle"


def test_no_corrections_while_open(session, windows):
    session.edit({"op": "key", "fifths": 1})
    session.undo()  # something to redo, too
    before = state(session.view())
    v = session.start_external_edit()
    assert v["edits"]["locked"] is True and v["edits"]["locked_reason"] == LOCKED
    for command in (lambda: session.edit({"op": "key", "fifths": 2}), session.undo, session.redo,
                    lambda: session.edit({"op": "move", "note_id": 0, "steps": 1})):
        with pytest.raises(SessionError) as e:
            command()
        assert str(e.value) == LOCKED
    assert state(session.view()) == before
    assert session.pin(0, 2, 5)["pins"] == {"0": [2, 5]}  # pins stay allowed
    v = session.end_external_edit()
    assert v["edits"]["locked"] is False and v["edits"]["locked_reason"] is None
    assert session.edit({"op": "key", "fifths": 2})["score"]["notation"]["key"] == 2


def test_done_with_unloaded_changes_says_so(session, tmp_path):
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    v = session.view()
    assert v["external"]["done_label"] == "Done without loading"
    assert session.external_status()["done_label"] == "Done without loading"
    v = session.end_external_edit()
    assert v["notices"] == [NOT_LOADED] and v["external"]["done_label"] == "Done"


def test_done_without_changes_says_nothing(session):
    session.start_external_edit()
    assert session.end_external_edit()["notices"] == []


def test_another_piece_with_unloaded_changes_says_so(session, tmp_path):
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    v = session.open_path(STUDY)
    assert v["external"]["state"] == "idle" and v["notices"] == [NOT_LOADED]


def two_part_file(tmp_path):
    from helpers import TWO_PART_SCORE, xml_note

    p = tmp_path / "two.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("E", 5), p2=xml_note("E", 3)), encoding="utf-8")
    return p


def test_a_part_change_ends_the_hand_off(windows, tmp_path):
    mode["convert"] = "ok"
    s = make_session()
    try:
        s.open_path(two_part_file(tmp_path))
        s.start_external_edit()
        v = s.set_instrument({"part": 1})
        assert v["external"]["state"] == "idle" and v["notices"] == []
        s.start_external_edit()
        save_in_musescore(mscz(s), STUDY.read_bytes())
        v = s.set_instrument({"part": 0})
        assert v["external"]["state"] == "idle" and v["notices"] == [NOT_LOADED]
        s.start_external_edit()
        v = s.set_instrument({"capo": 2})  # not a part change: the hand-off stays
        assert v["external"]["state"] == "open"
    finally:
        s.close()


def test_a_result_with_fewer_parts_shows_part_1(windows, tmp_path):
    mode["convert"] = "ok"
    s = make_session()
    try:
        s.open_path(two_part_file(tmp_path))
        s.set_instrument({"part": 1})
        before = state(s.view())
        s.start_external_edit()
        save_in_musescore(mscz(s), STUDY.read_bytes())  # one part only
        v = s.load_external_edit()
        assert v["document"]["part"] == 0 and v["document"]["parts"] == ["Guitar"]
        assert v["notices"] == [LOADED, FEWER_PARTS]
        assert v["score"]["stats"]["notes"] == 15
        s.end_external_edit()
        v = s.undo()
        assert v["document"]["part"] == 1 and state(v) == before
    finally:
        s.close()


def in_thread(fn):
    """Run ``fn`` in a thread; returns (thread, outcome) where outcome gets "result" or "error"."""
    outcome = {}

    def run():
        try:
            outcome["result"] = fn()
        except SessionError as e:
            outcome["error"] = str(e)

    t = threading.Thread(target=run)
    t.start()
    return t, outcome


def wait_for(check, seconds=10):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def start_during_conversion(session, action):
    """Start a hand-off with a delayed conversion, do ``action`` while it converts, return the outcome."""
    mode["convert"] = "delay"
    t, outcome = in_thread(session.start_external_edit)
    wait_for(lambda: session.external_status()["state"] == "starting")
    action()
    t.join(DELAY + 15)
    assert not t.is_alive()
    return outcome


def load_during_conversion(session, tmp_path, action):
    """Start, save, then load with a delayed conversion and do ``action`` while it converts."""
    session.start_external_edit()
    save_in_musescore(mscz(session), study_without_note(tmp_path))
    ext = session._external
    mode["convert"] = "delay"
    t, outcome = in_thread(session.load_external_edit)
    wait_for(lambda: ext.loading)
    action()
    t.join(DELAY + 15)
    assert not t.is_alive()
    return outcome


def test_another_piece_during_start(session, windows):
    outcome = start_during_conversion(session, lambda: session.open_sample())
    assert outcome["result"]["external"]["state"] == "idle" and windows == []
    v = session.view()
    assert v["document"]["name"] == "Sample study.musicxml" and v["external"]["state"] == "idle"


def test_done_during_start(session, windows):
    outcome = start_during_conversion(session, session.end_external_edit)
    assert outcome["result"]["external"]["state"] == "idle" and windows == []


def test_another_piece_during_load(session, tmp_path):
    outcome = load_during_conversion(session, tmp_path, session.open_sample)
    assert outcome["error"] == NOT_EDITING
    v = session.view()
    assert v["document"]["name"] == "Sample study.musicxml" and v["score"]["stats"]["notes"] == 15
    assert v["edits"]["count"] == 0


def test_done_during_load(session, tmp_path):
    outcome = load_during_conversion(session, tmp_path, session.end_external_edit)
    assert outcome["error"] == NOT_EDITING
    v = session.view()
    assert v["score"]["stats"]["notes"] == 15 and v["edits"]["count"] == 0


def test_corrections_during_load_are_refused(session, tmp_path):
    refused = []

    def correct():
        for command in (lambda: session.edit({"op": "key", "fifths": 1}), session.undo):
            try:
                command()
            except SessionError as e:
                refused.append(str(e))
        with pytest.raises(SessionError, match="already being loaded"):
            session.load_external_edit()

    outcome = load_during_conversion(session, tmp_path, correct)
    assert refused == [LOCKED, LOCKED]
    assert outcome["result"]["score"]["stats"]["notes"] == 14
    assert outcome["result"]["edits"]["count"] == 1


SCAN_FAKE = [sys.executable, str(Path(__file__).with_name("fake_audiveris.py"))]


@pytest.fixture
def scanning(windows):
    """A session with the fake MuseScore and the fake scanner, the study open."""
    mode["convert"] = "ok"
    s = Session(settings=Settings(musescore_path=sys.executable, audiveris_path=sys.executable),
                musescore_convert_command=fake_convert_command, musescore_open_command=fake_open_command,
                scan_command=lambda exe, src, out, **how: [*SCAN_FAKE, "-output", str(out), "--", "page" + src.suffix])
    s.open_path(STUDY)
    yield s
    s.close()


def test_a_scan_result_with_unloaded_changes_says_so(scanning, tmp_path):
    scanning.start_external_edit()
    save_in_musescore(mscz(scanning), study_without_note(tmp_path))
    scanning.open_bytes("page.png", b"x")
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["document"]["kind"] == "scan" and v["external"]["state"] == "idle"
    assert NOT_LOADED in v["notices"]


def test_a_scan_finishing_during_start(scanning, windows):
    outcome = start_during_conversion(scanning, lambda: (scanning.open_bytes("page.png", b"x"),
                                                         scanning.wait_for_scan(30)))
    assert outcome["result"]["external"]["state"] == "idle" and windows == []
    assert scanning.view()["document"]["kind"] == "scan"


def test_a_scan_finishing_during_load(scanning, tmp_path):
    outcome = load_during_conversion(scanning, tmp_path, lambda: (scanning.open_bytes("page.png", b"x"),
                                                                  scanning.wait_for_scan(30)))
    assert outcome["error"] == NOT_EDITING
    v = scanning.view()
    assert v["document"]["kind"] == "scan" and v["score"]["stats"]["notes"] == 15


def test_the_copy_for_musescore_has_no_string_or_fret_numbers(windows, tmp_path):
    src = tmp_path / "tabbed.musicxml"
    src.write_text(xml_score([xml_tab(xml_note("C", 4), 5, 3) + xml_note("D", 4)]), encoding="utf-8")
    s = make_session(work_dir=tmp_path / "work")
    try:
        s.open_path(src)
        s.start_external_edit()
        start = (tmp_path / "work" / "musescore-1" / "start.musicxml").read_text(encoding="utf-8")
        assert "<pitch>" in start and "<string>" not in start and "<fret>" not in start
    finally:
        s.close()
