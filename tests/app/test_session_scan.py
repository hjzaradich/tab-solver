import json
import logging
import sys
import time
from pathlib import Path

import pytest

from tabapp.scan import AUDIVERIS_URL, HOMR_URL
from tabapp.session import Session, SessionError
from tabapp.settings import Settings

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
FAKE = [sys.executable, str(Path(__file__).with_name("fake_audiveris.py"))]
IDLE = {"state": "idle", "message": "", "file": ""}
FAKE_HOMR = [sys.executable, str(Path(__file__).with_name("fake_homr.py"))]
NO_SCANNER = ("Scanning needs one of the free programs homr or Audiveris, and neither was found on this "
              "computer. Install one, then try again. (Scanner… shows where Tab Solver looks.)")


def program(view, engine):
    """One program of the Scanner dialog, by id."""
    return next(p for p in view["scanner"]["programs"] if p["id"] == engine)


def audiveris(view):
    """What the tests of Audiveris' location look at: (chosen path, found)."""
    p = program(view, "audiveris")
    return p["path"], p["found"]

# The session copies every scan source to ".../input<suffix>", so the fake engine cannot see
# the original name. The command is therefore built from the name the test last uploaded.
mode = {"stem": "page"}


@pytest.fixture
def scanning():
    """A session whose scanner is the fake engine; closing it kills any scan still running."""
    mode["stem"] = "page"
    s = Session(settings=Settings(audiveris_path=sys.executable),
                scan_command=lambda exe, src, out, **how: fake_scan(mode["stem"] + src.suffix, out, **how),
                scan_export_command=fake_export)
    yield s
    s.close()


def fake_scan(name, out, *, curved=False, sheets=()):
    """A scan command for the fake engine, taking the same options as ``audiveris_command``."""
    chosen = ["-sheets", *map(str, sheets)] if sheets else []
    again = ["-constant", "org.audiveris.omr.sheet.grid.LinesRetriever.maxSlopeDiff=0.3"] if curved else []
    return [*FAKE, "-output", str(out), *chosen, *again, "--", name]


def fake_export(exe, book, out, sheets):
    """The salvage run's command for the fake engine, shaped like ``audiveris_export_command``."""
    return [*FAKE, "-batch", "-export", "-output", str(out), "-sheets", *map(str, sheets), "--", str(book)]


@pytest.fixture
def scan(scanning):
    """``scan(name, data=b"x")``: upload ``name`` to the scanning session, picking the fake's mode."""
    def run(name, data=b"x"):
        mode["stem"] = Path(name).stem
        return scanning.open_bytes(name, data)
    return run


@pytest.fixture
def session():
    s = Session()
    yield s
    s.close()


@pytest.fixture
def no_install(tmp_path, monkeypatch):
    """No Audiveris anywhere except where a test puts one."""
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        d = tmp_path / "env" / var
        d.mkdir(parents=True)
        monkeypatch.setenv(var, str(d))
    monkeypatch.delenv("AUDIVERIS_EXE", raising=False)
    monkeypatch.setenv("PATH", "")
    monkeypatch.chdir(tmp_path / "env")


def wait_until(check, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


def state(v):
    v = json.loads(json.dumps(v))
    v.pop("notices")
    if v["score"]:
        v["score"]["stats"].pop("solve_ms")
    return v


# --- A successful scan ---

def test_scan_opens_result(scanning):
    v = scanning.open_bytes("page.pdf", b"%PDF-")
    assert v["scan"] == {"state": "running", "message": "Reading the page…", "file": "page.pdf"}
    assert v["document"] is None
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"] == IDLE
    assert v["document"] == {"name": "page.pdf", "kind": "scan", "parts": v["document"]["parts"],
                             "part": 0, "has_original": True, "original_kind": "pdf",
                             "revision": 1, "original_revision": 1, "id": 1}
    assert v["document"]["parts"] == ["Guitar"]
    assert v["score"]["stats"]["notes"] == 15 and v["notices"] == []
    assert scanning.original_path().read_bytes() == b"%PDF-"
    assert scanning.export("text")[0] == "page.tab.txt"
    assert scanning.export("musicxml")[0] == "page.tab.musicxml"


def test_scan_through_open_path_copies_the_source(scanning, tmp_path):
    page = tmp_path / "Page One.PNG"
    page.write_bytes(b"\x89PNG")
    v = scanning.open_path(page)
    assert v["scan"]["state"] == "running" and v["scan"]["file"] == "Page One.PNG"
    scanning.wait_for_scan(30)
    original = scanning.original_path()
    assert original == scanning._work_dir / "scan-1" / "input.png"
    # The page shows an image (not a PDF frame) for a scanned picture.
    assert scanning.view()["document"]["original_kind"] == "image"
    assert original.read_bytes() == b"\x89PNG" and page.exists()
    assert scanning.view()["document"]["name"] == "Page One.PNG"


def test_scan_folders_are_numbered(scan, scanning):
    scan("page.pdf", b"one")
    scanning.wait_for_scan(30)
    scan("page.jpg", b"two")
    scanning.wait_for_scan(30)
    assert scanning.original_path() == scanning._work_dir / "scan-2" / "input.jpg"
    assert scanning.original_path().read_bytes() == b"two"
    # Nothing the scanner or the session wrote is outside the work dir's scan folders and copies.
    assert sorted(p.name for p in scanning._work_dir.iterdir()) == ["scan-1", "scan-2", "source.musicxml", "upload"]


@pytest.mark.parametrize("suffix", [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".PDF"])
def test_every_scan_suffix_starts_a_scan(scan, scanning, suffix):
    assert scan("page" + suffix)["scan"]["state"] == "running"
    scanning.wait_for_scan(30)
    assert scanning.view()["document"]["kind"] == "scan"


def test_two_movements_notice(scan, scanning):
    scan("two.pdf")
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["notices"] == ["The scan contains 2 movements. Showing the first."]
    assert v["scan"] == IDLE and v["document"]["name"] == "two.pdf"
    assert scanning.view()["notices"] == []


def test_scan_status_does_not_consume_notices(scan, scanning):
    scan("two.pdf")
    scanning.wait_for_scan(30)
    assert scanning.scan_status() == IDLE
    assert scanning.scan_status() == IDLE
    assert scanning.view()["notices"] == ["The scan contains 2 movements. Showing the first."]


def test_scan_status_matches_view(scan, scanning):
    v = scan("page.pdf")
    assert scanning.scan_status() == v["scan"]
    assert set(scanning.scan_status()) == {"state", "message", "file"}
    scanning.wait_for_scan(30)
    assert scanning.scan_status() == scanning.view()["scan"] == IDLE


def test_scan_result_replaces_pins_and_keeps_instrument(scan, scanning):
    scanning.open_path(STUDY)
    scanning.set_instrument({"open_reach": 6})
    scanning.pin(0, 2, 5)
    scan("page.pdf")
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["document"]["kind"] == "scan" and v["pins"] == {}
    assert v["instrument"]["open_reach"] == 6


def test_scan_is_logged(scan, scanning, caplog):
    caplog.set_level(logging.INFO, logger="tabapp")
    scan("page.pdf")
    scanning.wait_for_scan(30)
    messages = [r.getMessage() for r in caplog.records]
    assert "scan started: page.pdf" in messages and "scan finished: page.pdf" in messages
    assert any(m.startswith("opened page.pdf: 15 notes") for m in messages)


# --- Failures ---

@pytest.mark.parametrize("name", ["fail.png", "empty.pdf"])
def test_failed_scan_keeps_previous_document(scan, scanning, name):
    scanning.open_path(STUDY)
    scanning.pin(0, 2, 5)
    before = state(scanning.view())
    scan(name)
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"]["state"] == "error" and v["scan"]["file"] == name
    assert v["scan"]["message"] == "The scanner did not find any music in this file.\nfake: start\nfake: done"
    assert v["document"]["name"] == "study.musicxml"
    after = state(v)
    after.pop("scan"), before.pop("scan")
    assert after == before
    # The next successful open resets the state.
    scanning.open_path(STUDY)
    assert scanning.view()["scan"] == IDLE


def test_failed_scan_is_logged_with_traceback(scan, scanning, caplog):
    scan("fail.pdf")
    scanning.wait_for_scan(30)
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].exc_info is not None


def test_next_scan_start_resets_an_error(scan, scanning):
    scan("fail.pdf")
    scanning.wait_for_scan(30)
    assert scanning.scan_status()["state"] == "error"
    assert scan("page.pdf")["scan"] == {"state": "running", "message": "Reading the page…", "file": "page.pdf"}
    scanning.wait_for_scan(30)
    assert scanning.scan_status() == IDLE


def test_failed_open_keeps_a_scan_error(scan, scanning):
    scan("fail.pdf")
    scanning.wait_for_scan(30)
    with pytest.raises(SessionError):
        scanning.open_bytes("bad.musicxml", b"hello")
    assert scanning.scan_status()["state"] == "error"


def test_unreadable_scan_result_is_a_scan_error(scan, scanning, monkeypatch, caplog):
    scanning.open_path(STUDY)
    before = state(scanning.view())

    def broken(*args, **kwargs):
        raise ValueError("not valid XML")

    monkeypatch.setattr("tabapp.session.to_plain_xml", broken)
    scan("page.pdf")
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"] == {"state": "error", "message": "The scanner's result could not be read: not valid XML.",
                         "file": "page.pdf"}
    after = state(v)
    after.pop("scan"), before.pop("scan")
    assert after == before and scanning.original_path() is None
    assert any(r.levelno == logging.ERROR and r.exc_info for r in caplog.records)


def test_scanner_that_cannot_start(scanning, monkeypatch, tmp_path):
    scanning._scan_command = lambda exe, src, out, **how: [str(tmp_path / "nope.exe")]
    scanning.open_bytes("page.pdf", b"x")
    scanning.wait_for_scan(30)
    status = scanning.scan_status()
    assert status["state"] == "error" and status["message"].startswith("The scanner could not be started: ")


def test_unexpected_error_in_the_scan_thread_ends_in_error_state(scan, scanning, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr("tabapp.scan.run_scan", broken)
    scan("page.pdf")
    scanning.wait_for_scan(30)
    assert scanning.scan_status() == {"state": "error", "file": "page.pdf",
                                      "message": "The scan stopped because of an unexpected problem."}


def test_scan_source_that_does_not_exist(scanning, tmp_path):
    with pytest.raises(SessionError) as e:
        scanning.open_path(tmp_path / "gone.pdf")
    assert str(e.value) == "Cannot open gone.pdf: the file does not exist."
    assert scanning.scan_status() == IDLE
    assert not (scanning._work_dir / "scan-1").exists()


# --- Concurrency ---

def test_second_scan_is_refused_while_running(scan, scanning, tmp_path):
    scan("slow.pdf")
    with pytest.raises(SessionError) as e:
        scan("other.png", b"y")
    assert str(e.value) == "A scan is already running."
    page = tmp_path / "x.png"
    page.write_bytes(b"x")
    with pytest.raises(SessionError, match=r"^A scan is already running\.$"):
        scanning.open_path(page)
    assert scanning.scan_status() == {"state": "running", "message": "Reading the page…", "file": "slow.pdf"}
    assert not (scanning._work_dir / "scan-2").exists()
    # The upload of the refused file was not written either.
    assert [p.name for p in (scanning._work_dir / "upload").iterdir()] == ["upload.pdf"]
    assert (scanning._work_dir / "upload" / "upload.pdf").read_bytes() == b"x"


def test_close_during_a_scan_kills_it_quickly(scan, scanning):
    scan("slow.pdf")
    assert wait_until(lambda: scanning._scan_proc is not None)
    proc, thread, work = scanning._scan_proc, scanning._scan_thread, scanning._work_dir
    start = time.monotonic()
    scanning.close()
    assert time.monotonic() - start < 10
    assert proc.poll() is not None and not thread.is_alive() and not work.exists()
    scanning.close()  # still safe twice


def test_close_right_after_starting_a_scan(scan, scanning):
    # Closing may race with the scanner starting up; either way it must end quickly and cleanly.
    scan("slow.pdf")
    thread, work = scanning._scan_thread, scanning._work_dir
    start = time.monotonic()
    scanning.close()
    assert time.monotonic() - start < 10
    assert not thread.is_alive() and not work.exists()


def test_scanner_started_after_close_is_killed(scanning):
    # The scan thread registers its process after close(): it must kill it itself.
    import subprocess
    scanning.close()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    start = time.monotonic()
    scanning._scan_started(proc)
    assert proc.poll() is not None and time.monotonic() - start < 10
    assert scanning._scan_proc is None


def test_working_on_the_open_piece_during_a_scan(scan, scanning):
    scanning.open_path(STUDY)
    scan("slow.pdf")
    v = scanning.pin(0, 2, 5)
    assert v["pins"] == {"0": [2, 5]} and v["scan"]["state"] == "running"
    assert scanning.set_instrument({"capo": 1})["scan"]["state"] == "running"
    assert scanning.export("text")[0] == "study.tab.txt"
    assert scanning.original_path() is None


def test_opening_a_file_during_a_scan_then_the_scan_replaces_it(scan, scanning):
    # Holding the lock keeps the scan thread from finishing between these steps.
    with scanning._lock:
        scan("page.pdf")
        v = scanning.open_path(STUDY)
        assert v["document"]["name"] == "study.musicxml"
        assert v["scan"] == {"state": "running", "message": "Reading the page…", "file": "page.pdf"}
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["document"]["name"] == "page.pdf" and v["document"]["kind"] == "scan"
    assert v["scan"] == IDLE


def test_progress_text_from_scanner_output(tmp_path):
    line = "INFO  [page]            StepMonitoring 98   | HEADS"
    code = f"import time; print({line!r}, flush=True); print('INFO  [p]  Other 1  | x', flush=True); time.sleep(30)"
    s = Session(settings=Settings(audiveris_path=sys.executable),
                scan_command=lambda exe, src, out, **how: [sys.executable, "-c", code])
    try:
        s.open_bytes("page.pdf", b"x")
        assert wait_until(lambda: s.scan_status()["message"] == "Reading the notes…")
        assert s.scan_status() == {"state": "running", "message": "Reading the notes…", "file": "page.pdf"}
    finally:
        start = time.monotonic()
        s.close()
        assert time.monotonic() - start < 10


def test_fake_engine_lines_keep_the_first_message(scan, scanning):
    lines = []
    original = scanning._scan_output
    scanning._scan_output = lambda line: (lines.append((line, scanning.scan_status()["message"])),
                                          original(line))
    scan("page.pdf")
    scanning.wait_for_scan(30)
    assert lines == [("fake: start", "Reading the page…"), ("fake: done", "Reading the page…")]


# --- The scanner's location ---

def test_missing_scanner(session, monkeypatch):
    monkeypatch.setattr("tabapp.session.find_audiveris", lambda configured="": None)
    with pytest.raises(SessionError) as e:
        session.open_bytes("page.pdf", b"x")
    assert str(e.value) == NO_SCANNER
    v = session.view()
    assert v["scanner"]["found"] is False and v["scan"] == IDLE
    assert not list(session._work_dir.glob("scan-*"))


def test_scanner_view(no_install, tmp_path):
    exe = tmp_path / "Audiveris.exe"
    exe.write_text("", encoding="utf-8")
    s = Session(Settings(audiveris_path=str(exe)))
    try:
        assert program(s.view(), "audiveris") == {
            "id": "audiveris", "name": "Audiveris", "found": True, "path": str(exe),
            "status": "Audiveris found", "location": str(exe),
            "about": "Reads PDFs and clean scans. Install it once and Tab Solver finds it by itself.",
            "link_label": "Get Audiveris", "download_url": AUDIVERIS_URL}
        assert s.view()["scanner"]["found"] is True
        exe.unlink()  # found reflects the file system at call time
        p = program(s.view(), "audiveris")
        assert (p["found"], p["status"], p["location"]) == (False, "Audiveris not found", str(exe))
        assert s.view()["scanner"]["found"] is False
    finally:
        s.close()


def test_scanner_found_automatically(no_install, tmp_path, monkeypatch):
    exe = tmp_path / "env" / "ProgramFiles" / "Audiveris" / "Audiveris.exe"
    exe.parent.mkdir()
    exe.write_text("", encoding="utf-8")
    s = Session()
    try:
        p = program(s.view(), "audiveris")
        assert (p["path"], p["found"], p["location"]) == ("", True, "Found automatically")
    finally:
        s.close()


def test_set_audiveris_path(session, no_install, tmp_path):
    with pytest.raises(SessionError) as e:
        session.set_audiveris_path(str(tmp_path / "nope.exe"))
    assert str(e.value) == "That file does not exist."
    with pytest.raises(SessionError, match=r"^That file does not exist\.$"):
        session.set_audiveris_path(str(tmp_path))  # a folder is not a program
    exe = tmp_path / "Audiveris.exe"
    exe.write_text("", encoding="utf-8")
    v = session.set_audiveris_path(str(exe))
    assert audiveris(v) == (str(exe), True)
    assert Settings.load().audiveris_path == str(exe)
    v = session.set_audiveris_path("")
    assert audiveris(v) == ("", False) and program(v, "audiveris")["location"] == ""
    assert Settings.load().audiveris_path == ""


def test_bad_audiveris_path_changes_nothing(session, no_install, tmp_path):
    exe = tmp_path / "Audiveris.exe"
    exe.write_text("", encoding="utf-8")
    session.set_audiveris_path(str(exe))
    with pytest.raises(SessionError):
        session.set_audiveris_path(str(tmp_path / "nope.exe"))
    assert audiveris(session.view()) == (str(exe), True)
    assert Settings.load().audiveris_path == str(exe)


def test_configured_scanner_is_used(tmp_path):
    exe = tmp_path / "MyAudiveris.exe"
    exe.write_text("", encoding="utf-8")
    seen = []

    def command(exe_path, src, out, **how):
        seen.append(exe_path)
        return fake_scan("page" + src.suffix, out, **how)

    s = Session(scan_command=command)
    try:
        s.set_audiveris_path(str(exe))
        s.open_bytes("page.pdf", b"x")
        s.wait_for_scan(30)
        assert seen == [exe] and s.scan_status() == IDLE
    finally:
        s.close()


def test_wait_for_scan_without_a_scan(session):
    session.wait_for_scan(0)
    session.wait_for_scan()


# --- final fix wave, item G: scan robustness ---

def test_scan_after_close_is_refused_before_anything_is_written(scanning, tmp_path):
    page = tmp_path / "page.pdf"
    page.write_bytes(b"x")
    scanning.close()
    for attempt in (lambda: scanning.open_path(page), lambda: scanning.open_bytes("page.pdf", b"x")):
        with pytest.raises(SessionError) as e:
            attempt()
        assert str(e.value) == "Tab Solver is closing."
    assert not scanning._work_dir.exists()
    assert scanning._scan_thread is None


def _broken(*args, **kwargs):
    raise OSError(13, "Access is denied")


@pytest.mark.parametrize("where", ["command", "thread"])
def test_scan_that_cannot_start_leaves_the_state_idle(scanning, monkeypatch, tmp_path, where):
    if where == "command":
        scanning._scan_command = _broken
    else:
        monkeypatch.setattr("tabapp.session.threading.Thread.start", _broken)
    scanning.open_path(STUDY)
    before = state(scanning.view())
    with pytest.raises(SessionError) as e:
        scanning.open_bytes("page.pdf", b"x")
    assert str(e.value) == "The scanner could not be started: Access is denied"
    assert scanning.scan_status() == IDLE
    assert not (scanning._work_dir / "scan-1").exists()
    assert state(scanning.view()) == before
    monkeypatch.undo()
    scanning._scan_command = lambda exe, src, out, **how: fake_scan("page" + src.suffix, out, **how)
    scanning.open_bytes("page.pdf", b"x")  # the next scan works
    scanning.wait_for_scan(30)
    assert scanning.view()["document"]["kind"] == "scan"


def test_unexpected_error_while_loading_the_result_ends_in_error_state(scan, scanning, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("loader bug")

    monkeypatch.setattr(scanning, "_load_music", broken)
    scan("page.pdf")
    scanning.wait_for_scan(30)
    assert scanning.scan_status() == {"state": "error", "file": "page.pdf",
                                      "message": "The scan stopped because of an unexpected problem."}


def test_late_output_from_an_old_scan_is_ignored(scanning, monkeypatch):
    import threading

    from tabapp.scan import ScanError

    handlers, release = [], threading.Event()

    def fake_run_scan(command, out_dir, *, on_output=None, on_start=None, **kw):
        handlers.append(on_output)
        if len(handlers) == 1:
            raise ScanError("first scan failed")
        release.wait(30)
        raise ScanError("second scan stopped")

    monkeypatch.setattr("tabapp.scan.run_scan", fake_run_scan)
    step = "INFO  [page]            StepMonitoring 98   | HEADS"
    scanning.open_bytes("one.pdf", b"x")
    scanning.wait_for_scan(30)
    scanning.open_bytes("two.pdf", b"x")
    try:
        assert wait_until(lambda: len(handlers) == 2)
        handlers[0](step)  # a late line from scan 1
        assert scanning.scan_status() == {"state": "running", "message": "Reading the page…",
                                          "file": "two.pdf"}
        handlers[1](step)
        assert scanning.scan_status()["message"] == "Reading the notes…"
    finally:
        release.set()
        scanning.wait_for_scan(30)


# --- final fix wave, item H: scan preview ---

@pytest.mark.parametrize("suffix, kind", [
    (".pdf", "pdf"), (".png", "image"), (".jpg", "image"), (".jpeg", "image"), (".bmp", "image"),
    (".tif", "unsupported"), (".TIFF", "unsupported"),
])
def test_original_kind_by_suffix(scan, scanning, suffix, kind):
    # WebView2/Chromium cannot draw TIFF in an <img>, so the page shows a sentence instead.
    scan("page" + suffix)
    scanning.wait_for_scan(30)
    assert scanning.view()["document"]["original_kind"] == kind


def test_revision_rises_with_every_loaded_document(scan, scanning, tmp_path):
    revisions = []
    for name in ("page.png", "page.png"):  # two scans with the same name are told apart
        scan(name)
        scanning.wait_for_scan(30)
        revisions.append(scanning.view()["document"]["revision"])
    revisions.append(scanning.open_path(STUDY)["document"]["revision"])
    project = tmp_path / "p.tabproj"
    name, data = scanning.export("project")
    project.write_bytes(data)
    revisions.append(scanning.open_path(project)["document"]["revision"])
    assert revisions == [1, 2, 3, 4]
    # Commands that do not load a document keep the revision.
    assert scanning.pin(0, 2, 5)["document"]["revision"] == 4
    assert scanning.set_instrument({"capo": 1})["document"]["revision"] == 4
    with pytest.raises(SessionError):
        scanning.open_bytes("bad.musicxml", b"nope")
    assert scanning.view()["document"]["revision"] == 4


def test_a_correction_raises_the_revision_but_not_the_originals(scan, scanning):
    # The page keys the scanned page's preview on original_revision, so a correction does
    # not reload the picture the player is comparing with.
    scan("page.png")
    scanning.wait_for_scan(30)
    assert scanning.view()["document"]["original_revision"] == 1
    v = scanning.edit({"op": "key", "fifths": 1})
    assert (v["document"]["revision"], v["document"]["original_revision"]) == (2, 1)
    v = scanning.undo()
    assert (v["document"]["revision"], v["document"]["original_revision"]) == (3, 1)
    assert scanning.open_path(STUDY)["document"]["original_revision"] is None


# --- Phone photos: the salvage pass and the quality notices ---

SKIPPED_1 = "1 page had no readable music and was skipped."
SMALL_11 = ("This picture is small: its staff lines are about 11 pixels apart, and the scanner works best "
            "at 20 or more. Expect mistakes. Scan at 300 dpi, or photograph the page flat and closer.")
CLEFS_3 = "The scanner could not read the clef on 3 staves, so some notes may be wrong."


def test_scan_of_a_photo_with_a_hidden_preview_opens(scan, scanning):
    scan("preview.jpg")
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"] == IDLE
    assert v["document"]["kind"] == "scan" and v["document"]["name"] == "preview.jpg"
    assert v["score"]["stats"]["notes"] == 15
    assert v["notices"] == [SKIPPED_1, SMALL_11, CLEFS_3]
    assert scanning.view()["notices"] == []


def test_a_normal_scan_adds_no_quality_notices(scan, scanning):
    scan("page.png")
    scanning.wait_for_scan(30)
    assert scanning.view()["notices"] == []


def test_a_page_without_staff_lines_says_so(scan, scanning):
    scan("nostaff.jpg")
    scanning.wait_for_scan(30)
    message = scanning.scan_status()["message"]
    assert message.split("\n")[:2] == [
        "The scanner did not find any music in this file.",
        "It could not find staff lines: the picture may be too small, blurred or tilted."]
    assert "java." not in message and "\nat " not in message


def report(**kw):
    from tabapp.scan import ScanReport
    return ScanReport(**{"sheets": None, "invalid_sheets": (), "interline": None, "clefless_staves": 0, **kw})


LOST_5 = "The scanner could not write out bar 5, so it is missing here."


@pytest.mark.parametrize("files, rep, skipped, expected", [
    (1, report(), (), []),
    (1, report(interline=16), (), []),  # 16 and more is big enough
    (1, report(interline=15), (), [
        "This picture is small: its staff lines are about 15 pixels apart, and the scanner works best "
        "at 20 or more. Expect mistakes. Scan at 300 dpi, or photograph the page flat and closer."]),
    (1, report(clefless_staves=1), (), ["The scanner could not read the clef on 1 staff, so some notes may be wrong."]),
    (1, report(), (2,), [SKIPPED_1]),
    (1, report(lost_measures=(5,)), (), [LOST_5]),
    (1, report(lost_measures=(5, 9)), (), ["The scanner could not write out bars 5 and 9, so they are missing here."]),
    (1, report(lost_measures=(5, 9, 12)), (), [
        "The scanner could not write out bars 5, 9 and 12, so they are missing here."]),
    (1, report(clefless_staves=1, lost_measures=(3,)), (), [
        "The scanner could not read the clef on 1 staff, so some notes may be wrong.",
        "The scanner could not write out bar 3, so it is missing here."]),
    (2, report(sheets=5, invalid_sheets=(1, 4), interline=11, clefless_staves=3), (1, 4), [
        "The scan contains 2 movements. Showing the first.",
        "2 pages had no readable music and were skipped.", SMALL_11, CLEFS_3]),
])
def test_scan_notices(files, rep, skipped, expected):
    from tabapp.scan import ScanResult
    from tabapp.session import _scan_notices
    result = ScanResult([Path(f"m{n}.mxl") for n in range(files)], rep, skipped)
    assert _scan_notices(result) == expected


def test_close_during_the_salvage_pass_kills_it(tmp_path):
    # The salvage run is the third process here: the first reading, a second reading
    # that fails like the first (the fake's "preview" mode), then the export.
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    s = Session(settings=Settings(audiveris_path=sys.executable),
                scan_command=lambda exe, src, out, **how: fake_scan("preview" + src.suffix, out, **how),
                scan_export_command=lambda exe, book, out, sheets: sleeper)
    s.open_bytes("photo.jpg", b"x")
    assert wait_until(lambda: s._scan_proc is not None and s._scan_proc.args == sleeper)
    proc, thread = s._scan_proc, s._scan_thread
    start = time.monotonic()
    s.close()
    assert time.monotonic() - start < 10
    assert proc.poll() is not None and not thread.is_alive()


# --- A page that bends (a photo of an open book): the second reading; bars lost by the scanner ---

CLEFS_2 = "The scanner could not read the clef on 2 staves, so some notes may be wrong."


def test_a_curved_page_is_read_a_second_time(scan, scanning, caplog):
    with caplog.at_level(logging.INFO, logger="tabapp"):
        scan("curved.jpg")
        scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"] == IDLE and v["document"]["name"] == "curved.jpg"
    assert v["score"]["stats"]["notes"] == 15
    assert v["notices"] == []  # the second reading found every clef
    assert "reading again with the curved-page settings" in caplog.text
    assert "using the second reading" in caplog.text
    # The second reading has its own folder next to the first one's.
    assert (scanning._work_dir / "scan-1" / "out-curved" / "curved" / "curved.mxl").is_file()


@pytest.mark.parametrize("name", ["curvedsame.jpg", "curvedbroken.jpg"])
def test_a_second_reading_that_is_no_better_keeps_the_first(scan, scanning, name):
    scan(name)
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"] == IDLE and v["score"]["stats"]["notes"] == 15
    assert v["notices"] == [CLEFS_2]


def test_a_curved_photo_with_a_hidden_preview(scan, scanning):
    scan("previewcurved.jpg")
    scanning.wait_for_scan(30)
    v = scanning.view()
    assert v["scan"] == IDLE and v["score"]["stats"]["notes"] == 15
    assert v["notices"] == [SKIPPED_1, SMALL_11]


def test_a_bar_the_scanner_lost_is_named(scan, scanning):
    scan("lost.png")
    scanning.wait_for_scan(30)
    assert scanning.view()["notices"] == [LOST_5]


def second_reading_session(code):
    """A session whose first reading misses two clefs and whose second reading runs ``code``."""
    def command(exe, src, out, *, curved=False, sheets=()):
        if curved:
            return [sys.executable, "-c", code]
        return fake_scan("curved" + src.suffix, out)

    return Session(settings=Settings(audiveris_path=sys.executable), scan_command=command)


def test_progress_text_says_when_the_page_is_read_again():
    line = "INFO  [page]            StepMonitoring 98   | HEADS"
    s = second_reading_session(f"import time; print({line!r}, flush=True); time.sleep(30)")
    try:
        s.open_bytes("photo.jpg", b"x")
        text = "Second try, for a curved page. Reading the notes…"
        assert wait_until(lambda: s.scan_status()["message"] == text)
        assert s.scan_status() == {"state": "running", "file": "photo.jpg", "message": text}
    finally:
        s.close()


def test_the_second_try_text_shows_before_the_scanner_says_anything():
    s = second_reading_session("import time; time.sleep(30)")
    try:
        s.open_bytes("photo.jpg", b"x")
        assert wait_until(lambda: s.scan_status()["message"] == "Second try, for a curved page. Reading the page…")
    finally:
        s.close()


def test_the_next_scan_starts_without_the_second_try_text(scan, scanning):
    scan("curved.jpg")
    scanning.wait_for_scan(30)
    seen = []
    original = scanning._scan_output
    scanning._scan_output = lambda line: (original(line), seen.append(scanning.scan_status()["message"]))
    scanning._scan_command = lambda exe, src, out, **how: [
        sys.executable, "-c", "print('INFO  [p]  StepMonitoring 98  | HEADS')"]
    scanning.open_bytes("empty.pdf", b"x")
    scanning.wait_for_scan(30)
    assert seen == ["Reading the notes…"]


def test_close_during_the_second_reading_kills_it():
    s = second_reading_session("import time; time.sleep(30)")
    s.open_bytes("photo.jpg", b"x")
    assert wait_until(lambda: s.scan_status()["message"].startswith("Second try") and s._scan_proc is not None
                      and s._scan_proc.args[1] == "-c")
    proc, thread = s._scan_proc, s._scan_thread
    start = time.monotonic()
    s.close()
    assert time.monotonic() - start < 10
    assert proc.poll() is not None and not thread.is_alive()


# --- Two scanning programs: homr and Audiveris ---

HOMR_FAILED = "homr could not read this page, so Audiveris read it instead."
AUDIVERIS_FAILED = "Audiveris could not read this page, so homr read it instead."


def fake_homr(name, src):
    """A homr command for the fake program; ``name`` picks its behaviour (see fake_homr.py)."""
    return [*FAKE_HOMR, "--mode", Path(name).stem, "--no-title", str(src)]


@pytest.fixture
def both():
    """A session with both (fake) programs; ``both.used`` lists the programs whose command was built."""
    mode["stem"] = "page"
    used = []

    def audiveris_cmd(exe, src, out, **how):
        used.append("audiveris")
        return fake_scan(mode["stem"] + src.suffix, out, **how)

    def homr_cmd(exe, src):
        used.append("homr")
        return fake_homr(mode["stem"], src)

    s = Session(settings=Settings(audiveris_path=sys.executable, homr_path=sys.executable),
                scan_command=audiveris_cmd, scan_export_command=fake_export, scan_homr_command=homr_cmd)
    s.used = used
    yield s
    s.close()


def scan_with(session, name, data=b"x"):
    mode["stem"] = Path(name).stem
    session.open_bytes(name, data)
    session.wait_for_scan(30)
    return session.view()


def test_scanner_view_lists_both_programs_and_the_setting(both):
    scanner = both.view()["scanner"]
    assert scanner["engine"] == "auto" and scanner["found"] is True
    assert scanner["choices"] == [
        {"id": "auto", "label": "Automatic: homr for pictures, Audiveris for PDFs"},
        {"id": "homr", "label": "Always homr"},
        {"id": "audiveris", "label": "Always Audiveris"}]
    assert [p["id"] for p in scanner["programs"]] == ["homr", "audiveris"]
    homr = scanner["programs"][0]
    assert homr == {"id": "homr", "name": "homr", "found": True, "path": sys.executable,
                    "status": "homr found", "location": sys.executable, "about": homr["about"],
                    "link_label": "About homr", "download_url": HOMR_URL}
    assert homr["about"].startswith("Reads photos of sheet music best.")


@pytest.mark.parametrize("name", ["page.jpg", "page.JPEG", "page.png", "page.tif", "page.tiff", "page.bmp"])
def test_a_picture_is_read_by_homr(both, name):
    v = scan_with(both, name)
    assert v["scan"] == IDLE and v["notices"] == []
    assert v["document"]["kind"] == "scan" and v["document"]["name"] == name
    assert v["score"]["stats"]["notes"] == 15 and both.used == ["homr", "audiveris"]
    suffix = Path(name).suffix.lower()
    folder = both._work_dir / "scan-1"
    # homr wrote next to its own copy of the page; Audiveris never ran.
    assert (folder / "homr" / "input.musicxml").is_file() and not (folder / "out").exists()
    assert (folder / "homr" / f"input{suffix}").read_bytes() == b"x"
    assert both.original_path() == folder / f"input{suffix}"


def test_a_pdf_is_read_by_audiveris(both):
    v = scan_with(both, "page.pdf")
    assert v["scan"] == IDLE and v["notices"] == [] and v["score"]["stats"]["notes"] == 15
    folder = both._work_dir / "scan-1"
    assert (folder / "out" / "page" / "page.mxl").is_file()
    assert not list((folder / "homr").glob("*.musicxml"))


def test_audiveris_reads_a_picture_homr_could_not(both, caplog):
    with caplog.at_level(logging.INFO, logger="tabapp"):
        v = scan_with(both, "nohomr.png")
    assert v["scan"] == IDLE and v["score"]["stats"]["notes"] == 15
    assert v["notices"] == [HOMR_FAILED]
    assert "homr could not read the page (The scanner did not find any music in this file.); trying Audiveris" \
        in caplog.text
    assert "the page was read by Audiveris" in caplog.text


def test_homr_reads_a_pdf_audiveris_could_not(both):
    v = scan_with(both, "fail.pdf")
    assert v["scan"] == IDLE and v["score"]["stats"]["notes"] == 15
    assert v["notices"] == [AUDIVERIS_FAILED]


def test_the_notices_of_the_program_that_read_the_page_follow_the_fallback_notice(both):
    v = scan_with(both, "nohomrlost.png")
    assert v["notices"] == [HOMR_FAILED, LOST_5]


def test_when_both_programs_fail_the_last_one_tried_is_reported(both):
    v = scan_with(both, "nohomrnostaff.png")
    assert v["scan"]["state"] == "error" and v["document"] is None
    lines = v["scan"]["message"].split("\n")
    assert lines[0] == "The scanner did not find any music in this file."
    assert lines[1].startswith("It could not find staff lines")  # Audiveris' own reason
    v = scan_with(both, "nohomrfail.pdf")
    assert v["scan"]["state"] == "error"
    assert "No noteheads or clefs found" in v["scan"]["message"]  # homr was tried last on a PDF


@pytest.mark.parametrize("choice, name, used, notes", [
    ("homr", "page.pdf", "homr", 15), ("audiveris", "page.png", "audiveris", 15)])
def test_a_forced_program_reads_every_kind_of_file(both, choice, name, used, notes):
    assert both.set_scan_engine(choice)["scanner"]["engine"] == choice
    v = scan_with(both, name)
    assert v["scan"] == IDLE and v["notices"] == [] and v["score"]["stats"]["notes"] == notes
    assert both.used == [used]
    assert Settings.load().scan_engine == choice


def test_a_forced_program_has_no_fallback(both):
    both.set_scan_engine("homr")
    v = scan_with(both, "nohomr.png")
    assert v["scan"]["state"] == "error" and both.used == ["homr"]
    assert v["scan"]["message"].split("\n")[0] == "The scanner did not find any music in this file."


@pytest.mark.parametrize("bad", ["both", "", None, 1, ["homr"]])
def test_an_unknown_scan_engine_is_refused(both, bad):
    with pytest.raises(SessionError, match=r"^That scanner setting is not valid\.$"):
        both.set_scan_engine(bad)
    assert both.view()["scanner"]["engine"] == "auto" and Settings.load().scan_engine == "auto"


def test_only_homr_installed_reads_pdfs_too(monkeypatch):
    monkeypatch.setattr("tabapp.session.find_audiveris", lambda configured="": None)
    s = Session(settings=Settings(homr_path=sys.executable),
                scan_homr_command=lambda exe, src: fake_homr("page", src))
    try:
        v = scan_with(s, "page.pdf")
        assert v["scan"] == IDLE and v["notices"] == [] and v["score"]["stats"]["notes"] == 15
    finally:
        s.close()


def test_a_forced_program_that_is_missing_says_so(session, monkeypatch):
    monkeypatch.setattr("tabapp.session.find_audiveris", lambda configured="": None)
    session.set_scan_engine("homr")
    with pytest.raises(SessionError) as e:
        session.open_bytes("page.png", b"x")
    assert str(e.value) == ("The scanner is set to always use homr, which was not found on this computer. "
                            "Install it, or choose another setting under Scanner….")
    session.set_scan_engine("audiveris")
    with pytest.raises(SessionError, match="always use Audiveris"):
        session.open_bytes("page.png", b"x")
    assert session.view()["scan"] == IDLE and not list(session._work_dir.glob("scan-*"))


def test_set_homr_path(session, tmp_path):
    with pytest.raises(SessionError, match=r"^That file does not exist\.$"):
        session.set_homr_path(str(tmp_path / "nope.exe"))
    exe = tmp_path / "homr.exe"
    exe.write_text("", encoding="utf-8")
    v = session.set_homr_path(str(exe))
    assert (program(v, "homr")["path"], program(v, "homr")["found"]) == (str(exe), True)
    assert Settings.load().homr_path == str(exe) and Settings.load().audiveris_path == ""
    with pytest.raises(SessionError, match=r"^That scanner is not known\.$"):
        session.set_scanner_path("musescore", str(exe))
    v = session.set_homr_path("")
    assert program(v, "homr")["found"] is False and Settings.load().homr_path == ""


@pytest.mark.parametrize("line, text", [
    ("Starting Inference.", "Finding the staves…"),
    ("Running TrOmr inference on staff image 2", "Reading row 3…"),
    ("Result was written to x.musicxml", "Finishing…"),
])
def test_homr_progress_text(line, text):
    code = f"import time; print({line!r}, flush=True); time.sleep(30)"
    s = Session(settings=Settings(homr_path=sys.executable, scan_engine="homr"),
                scan_homr_command=lambda exe, src: [sys.executable, "-c", code])
    try:
        s.open_bytes("photo.png", b"x")
        assert s.scan_status()["file"] == "photo.png"
        assert wait_until(lambda: s.scan_status()["message"] == text)
    finally:
        s.close()


def test_progress_text_names_the_fallback():
    s = Session(settings=Settings(audiveris_path=sys.executable, homr_path=sys.executable),
                scan_command=lambda exe, src, out, **how: [sys.executable, "-c", "import time; time.sleep(30)"],
                scan_homr_command=lambda exe, src: fake_homr("nohomr", src))
    try:
        s.open_bytes("photo.jpg", b"x")
        text = "homr could not read this page. Trying Audiveris…"
        assert wait_until(lambda: s.scan_status()["message"] == text)
        assert s.scan_status() == {"state": "running", "file": "photo.jpg", "message": text}
    finally:
        s.close()


def test_the_second_try_prefix_does_not_leak_into_the_fallback():
    """Audiveris reads a PDF twice (missed clefs), its salvage run fails too, and homr takes over."""
    s = Session(settings=Settings(audiveris_path=sys.executable, homr_path=sys.executable),
                scan_command=lambda exe, src, out, **how: fake_scan("preview" + src.suffix, out, **how),
                scan_export_command=lambda exe, book, out, sheets: [sys.executable, "-c", "pass"],
                scan_homr_command=lambda exe, src: [sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        s.open_bytes("book.pdf", b"x")
        text = "Audiveris could not read this page. Trying homr…"
        assert wait_until(lambda: s.scan_status()["message"] == text)
        s._scan_output("Starting Inference.")
        assert s.scan_status()["message"] == "Finding the staves…"
    finally:
        s.close()


def test_close_during_homr_kills_it_and_starts_nothing_else(tmp_path):
    marker = tmp_path / "audiveris-ran.txt"
    wrote = f"open({str(marker)!r}, 'w').close()"
    s = Session(settings=Settings(audiveris_path=sys.executable, homr_path=sys.executable),
                scan_command=lambda exe, src, out, **how: [sys.executable, "-c", wrote],
                scan_homr_command=lambda exe, src: fake_homr("homrslow", src))
    s.open_bytes("photo.png", b"x")
    assert wait_until(lambda: s._scan_proc is not None)
    proc, thread = s._scan_proc, s._scan_thread
    started = time.monotonic()
    s.close()
    assert time.monotonic() - started < 15 and proc.poll() is not None
    assert not thread.is_alive() and not s._work_dir.exists()
    # The killed homr "failed", but the fallback must not answer a close by starting Audiveris.
    time.sleep(0.5)
    assert not marker.exists()


def test_a_second_scan_is_refused_while_homr_runs(both):
    mode["stem"] = "homrslow"
    both.open_bytes("homrslow.png", b"x")
    with pytest.raises(SessionError, match=r"^A scan is already running\.$"):
        both.open_bytes("other.png", b"x")
    assert not (both._work_dir / "scan-2").exists()


def test_the_page_copy_for_homr_is_made_only_when_homr_may_run(scan, scanning):
    scan("page.png")  # the scanning fixture has Audiveris only
    scanning.wait_for_scan(30)
    assert scanning.scan_status() == IDLE and not (scanning._work_dir / "scan-1" / "homr").exists()


# --- fixes after the review ---

def test_a_half_read_pdf_is_not_opened_as_the_whole_piece(tmp_path):
    """homr wrote page 1, failed on page 2 and exited 1: with no other program that is an error."""
    code = ("import sys; open(sys.argv[1], 'w', encoding='utf-8').write(open(sys.argv[2], encoding='utf-8').read()); "
            "print('An error occurred while processing input-2.png: No noteheads or clefs found', flush=True); "
            "sys.exit(1)")
    s = Session(settings=Settings(homr_path=sys.executable, scan_engine="homr"),
                scan_homr_command=lambda exe, src: [sys.executable, "-c", code,
                                                    str(Path(src).with_suffix(".musicxml")), str(STUDY)])
    try:
        v = scan_with(s, "book.pdf")
        assert v["document"] is None and v["scan"]["state"] == "error"
        assert v["scan"]["message"].split("\n")[0] == "The scanner stopped before it had read the whole file."
    finally:
        s.close()


def test_audiveris_takes_over_a_pdf_homr_only_half_read(both):
    both._scan_homr_command = lambda exe, src: [
        sys.executable, "-c", "import sys; open(sys.argv[1], 'w').write('x'); sys.exit(1)",
        str(Path(src).with_suffix(".musicxml"))]
    both.set_scan_engine("auto")
    v = scan_with(both, "page.png")
    assert v["scan"] == IDLE and v["notices"] == [HOMR_FAILED] and v["score"]["stats"]["notes"] == 15


@pytest.mark.parametrize("engine", [["homr"], None, 5, {"homr": 1}])
def test_a_scanner_that_is_not_a_word_is_refused_plainly(session, engine):
    with pytest.raises(SessionError, match=r"^That scanner is not known\.$"):
        session.set_scanner_path(engine, "")
