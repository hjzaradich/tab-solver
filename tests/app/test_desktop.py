"""Tests for the native window layer. No test opens a window or imports the real ``webview``."""

import json
import logging
import sys
import types
import webbrowser
from pathlib import Path

import pytest

from tabapp import __main__ as app_main
from tabapp import desktop
from tabapp.desktop import Bridge, _first_path, run_desktop, window_selftest
from tabapp.musescore import MUSESCORE_URL
from tabapp.scan import AUDIVERIS_URL
from tabapp.server import make_server
from tabapp.session import Session

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class FakeWindow:
    """Records create_file_dialog calls and returns a preset value."""

    def __init__(self, result=None):
        self.result = result
        self.calls = []
        self.events = types.SimpleNamespace(closed=_Event())
        self.destroyed = False

    def create_file_dialog(self, kind, **kw):
        self.calls.append((kind, kw))
        return self.result

    def evaluate_js(self, script):  # only the self-test uses it; see SelftestWindow
        raise AssertionError("unexpected evaluate_js")

    def destroy(self):
        self.destroyed = True


def make_fake_webview(window=None, start_error=None, with_file_dialog=True):
    """A stand-in for the ``webview`` module; ``start`` runs its function at once."""
    mod = types.ModuleType("webview")
    mod.created = []
    mod.started = []
    mod.window = window or FakeWindow()
    if with_file_dialog:
        mod.FileDialog = types.SimpleNamespace(OPEN="FD_OPEN", SAVE="FD_SAVE", FOLDER="FD_FOLDER")
    else:
        mod.OPEN_DIALOG, mod.SAVE_DIALOG = "OLD_OPEN", "OLD_SAVE"

    def create_window(title, url, **kw):
        mod.created.append((title, url, kw))
        return mod.window

    def start(func=None, *args, **kw):
        mod.started.append(kw)
        if start_error:
            raise start_error
        if func:
            func()

    mod.create_window, mod.start = create_window, start
    return mod


@pytest.fixture
def fake_webview(monkeypatch):
    """Install a fake ``webview`` for the test; returns it."""
    mod = make_fake_webview()
    monkeypatch.setitem(sys.modules, "webview", mod)
    return mod


@pytest.fixture
def session():
    s = Session()
    yield s
    s.close()


@pytest.fixture
def window(fake_webview):
    return fake_webview.window


def bridge_for(session, window):
    return Bridge(session, lambda: window)


# --- Bridge dialogs ---------------------------------------------------------

def test_open_dialog_opens_chosen_file(session, window):
    window.result = (str(STUDY),)
    v = bridge_for(session, window).open_dialog()
    assert v["document"]["name"] == "study.musicxml"
    kind, kw = window.calls[0]
    assert kind == "FD_OPEN" and kw["allow_multiple"] is False
    assert kw["file_types"][0].startswith("Music and scans (")
    assert kw["file_types"][0] == (
        "Music and scans (*.musicxml;*.xml;*.mxl;*.tabproj;*.pdf;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp)")
    assert kw["file_types"][1] == "All files (*.*)"


def test_open_dialog_cancelled(session, window):
    window.result = None
    assert bridge_for(session, window).open_dialog() is None
    assert session.view()["document"] is None


def test_open_dialog_reports_errors(session, window, tmp_path):
    doc = tmp_path / "letter.docx"
    doc.write_bytes(b"x")
    window.result = (str(doc),)
    r = bridge_for(session, window).open_dialog()
    assert r["error"].startswith("Cannot open") and r["error"].endswith("not supported.")


def test_save_dialog_writes_file(session, window, tmp_path):
    session.open_path(STUDY)
    out = tmp_path / "out.txt"
    window.result = str(out)  # a plain string, as SAVE may return
    assert bridge_for(session, window).save_dialog("text") == {"saved": str(out)}
    assert out.read_text(encoding="utf-8").startswith("study.musicxml")
    kind, kw = window.calls[0]
    assert kind == "FD_SAVE" and kw["save_filename"] == "study.tab.txt"
    assert kw["file_types"][-1] == "All files (*.*)"


def test_save_dialog_accepts_tuple_result(session, window, tmp_path):
    session.open_path(STUDY)
    out = tmp_path / "out.txt"
    window.result = (str(out),)
    assert bridge_for(session, window).save_dialog("text") == {"saved": str(out)}
    assert out.read_text(encoding="utf-8").startswith("study.musicxml")


def test_save_dialog_cancelled(session, window):
    session.open_path(STUDY)
    window.result = None
    assert bridge_for(session, window).save_dialog("text") == {"cancelled": True}


def test_save_dialog_without_document(session, window):
    assert bridge_for(session, window).save_dialog("text") == {"error": "Open a piece first."}
    assert window.calls == []


def test_save_dialog_reports_unwritable_folder(session, window, tmp_path):
    session.open_path(STUDY)
    window.result = str(tmp_path / "missing-folder" / "out.txt")
    r = bridge_for(session, window).save_dialog("text")
    assert r["error"].startswith("Could not save out.txt")


def test_choose_scanner(session, window, tmp_path):
    exe = tmp_path / "Audiveris.exe"
    exe.write_bytes(b"")
    window.result = (str(exe),)
    v = bridge_for(session, window).choose_scanner()
    assert v["scanner"]["found"] is True
    assert [(p["id"], p["path"]) for p in v["scanner"]["programs"]] == [("homr", ""), ("audiveris", str(exe))]
    assert window.calls[0][1]["file_types"] == ("Programs (*.exe)", "All files (*.*)")


def test_choose_scanner_for_homr(session, window, tmp_path):
    exe = tmp_path / "homr.exe"
    exe.write_bytes(b"")
    window.result = (str(exe),)
    v = bridge_for(session, window).choose_scanner("homr")
    homr, audiveris = v["scanner"]["programs"]
    assert (homr["id"], homr["path"], homr["found"]) == ("homr", str(exe), True)
    assert (audiveris["id"], audiveris["path"]) == ("audiveris", "")  # untouched


def test_choose_scanner_refuses_an_unknown_program_before_any_dialog(session, window):
    assert bridge_for(session, window).choose_scanner("../x") == {"error": "That scanner is not known."}
    assert bridge_for(session, window).choose_scanner(["homr"]) == {"error": "That scanner is not known."}
    assert bridge_for(session, window).choose_scanner(None) == {"error": "That scanner is not known."}
    assert window.calls == []


def test_choose_musescore(session, window, tmp_path):
    exe = tmp_path / "MuseScore4.exe"
    exe.write_bytes(b"")
    window.result = (str(exe),)
    v = bridge_for(session, window).choose_musescore()
    assert v["external"]["path"] == str(exe) and v["external"]["found"] is True
    kind, kw = window.calls[0]
    assert kind == "FD_OPEN" and kw["allow_multiple"] is False
    assert kw["file_types"] == ("Programs (*.exe)", "All files (*.*)")


def test_choose_musescore_cancelled_and_bad_path(session, window, tmp_path):
    window.result = None
    assert bridge_for(session, window).choose_musescore() is None
    window.result = (str(tmp_path / "nope.exe"),)
    assert bridge_for(session, window).choose_musescore() == {"error": "That file does not exist."}


def test_choose_scanner_cancelled_and_bad_path(session, window, tmp_path):
    window.result = ()
    assert bridge_for(session, window).choose_scanner() is None
    window.result = (str(tmp_path / "nope.exe"),)
    assert "error" in bridge_for(session, window).choose_scanner()


def test_dialogs_use_old_constants_without_file_dialog(session, monkeypatch):
    mod = make_fake_webview(with_file_dialog=False)
    monkeypatch.setitem(sys.modules, "webview", mod)
    session.open_path(STUDY)
    mod.window.result = None
    b = bridge_for(session, mod.window)
    b.open_dialog()
    b.save_dialog("text")
    assert [c[0] for c in mod.window.calls] == ["OLD_OPEN", "OLD_SAVE"]


def test_window_is_looked_up_lazily(session, window):
    holder = []
    b = Bridge(session, lambda: holder[0])  # built before the window exists
    holder.append(window)
    window.result = None
    assert b.open_dialog() is None


# --- external links and containment ------------------------------------------

def test_open_external_only_allows_the_two_download_pages(session, window, monkeypatch):
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    b = bridge_for(session, window)
    assert b.open_external(AUDIVERIS_URL) is True
    assert b.open_external(MUSESCORE_URL) is True
    assert opened == [AUDIVERIS_URL, MUSESCORE_URL]
    monkeypatch.setattr(webbrowser, "open", lambda url: False)  # no browser could be started
    assert b.open_external(AUDIVERIS_URL) is False
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    for url in ("https://example.com", "not-allowed", MUSESCORE_URL + "/", "http://musescore.org/download"):
        assert b.open_external(url) is False, url
    assert opened == [AUDIVERIS_URL, MUSESCORE_URL]


def test_unexpected_error_is_contained(session, window, monkeypatch, caplog):
    window.result = (str(STUDY),)

    def boom(path, display_name=None):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(session, "open_path", boom)
    with caplog.at_level(logging.ERROR):
        r = bridge_for(session, window).open_dialog()
    assert r == {"error": "Something went wrong. Details are in the log."}
    assert "kaboom" in caplog.text


def test_dialog_failure_is_contained(session, window):
    def broken(*a, **kw):
        raise OSError("dialog died")
    window.create_file_dialog = broken
    b = bridge_for(session, window)
    for call in (b.open_dialog, b.choose_scanner, b.choose_musescore, lambda: b.save_dialog("text")):
        assert "error" in call()


def test_bridge_exposes_only_its_five_methods(session, window):
    b = bridge_for(session, window)
    public = {n for n in dir(b) if not n.startswith("_")}
    assert public == {"open_dialog", "save_dialog", "choose_scanner", "choose_musescore", "open_external"}
    assert sorted(public) == sorted(desktop._BRIDGE_METHODS)
    assert not [n for n in vars(b) if not n.startswith("_")]


@pytest.mark.parametrize("result, expected", [
    (None, None), ((), None), ([], None), ("", None),
    ("a.txt", Path("a.txt")), (("a.txt",), Path("a.txt")), (["a.txt", "b.txt"], Path("a.txt")),
])
def test_first_path_handles_every_dialog_result_shape(result, expected):
    assert _first_path(result) == expected


def test_every_file_filter_is_valid_for_pywebview(session):
    """The real pywebview parser rejects odd filters at dialog time; check them all here."""
    parse = pytest.importorskip("webview.util").parse_file_type  # opens no window
    window = FakeWindow()  # no fake module here: the real one supplies FileDialog and the parser
    session.open_path(STUDY)
    b = bridge_for(session, window)
    b.open_dialog()
    b.choose_scanner()
    b.choose_musescore()
    saves = {}
    for fmt in desktop_formats():
        b.save_dialog(fmt)
        saves[fmt] = window.calls[-1][1]["file_types"]
    assert saves == {
        "musicxml": ("MusicXML (*.musicxml)", "All files (*.*)"),
        "text": ("Text (*.txt)", "All files (*.*)"),
        "project": ("Tab Solver project (*.tabproj)", "All files (*.*)"),
    }
    types = [t for _, kw in window.calls for t in kw["file_types"]]
    assert len(types) == 2 + 2 + 2 + 3 * 2
    for t in types:
        parse(t)  # raises ValueError when invalid


def desktop_formats():
    from tabapp.session import EXPORT_FORMATS
    return EXPORT_FORMATS


# --- run_desktop ---------------------------------------------------------------

def test_run_desktop_creates_window_and_starts(session, fake_webview):
    server = make_server(session)
    try:
        run_desktop(session, server, debug=True)
    finally:
        server.stop()
    (title, url, kw), = fake_webview.created
    assert (title, url) == ("Tab Solver", server.url)
    assert (kw["width"], kw["height"], kw["min_size"]) == (1280, 820, (900, 600))
    assert isinstance(kw["js_api"], Bridge)
    assert fake_webview.started == [{"debug": True}]
    assert fake_webview.window.events.closed.handlers


def test_webview_available_reflects_import(monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", None)  # makes `import webview` fail
    assert desktop.webview_available() is False
    monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    assert desktop.webview_available() is True


# --- window self-test ------------------------------------------------------------

class SelftestWindow(FakeWindow):
    """Answers the self-test's JavaScript with canned values."""

    def __init__(self, **overrides):
        super().__init__()
        self.answers = {
            "readyState": "complete", "title": "Tab Solver", "has_tab": True,
            "methods": ["choose_musescore", "choose_scanner", "open_dialog", "open_external", "save_dialog"],
            "roundtrip": {"v": False}, "counts": {"notes": 12, "frets": 12},
        }
        self.answers.update(overrides)

    def evaluate_js(self, script):
        a = self.answers
        if script == "document.readyState":
            return a["readyState"]
        if script == "document.title":
            return a["title"]
        if "getElementById('tab')" in script:
            return a["has_tab"]
        if "Object.keys" in script:
            return a["methods"]
        if script == "window.__roundtrip":
            return a["roundtrip"]
        if "open_external" in script or "sample-button" in script:
            return True
        if "data-note-id" in script:
            return a["counts"]
        raise AssertionError(script)


def run_selftest(session, monkeypatch, window, timeout=1.0, **kw):
    mod = make_fake_webview(window, **kw)
    monkeypatch.setitem(sys.modules, "webview", mod)
    server = make_server(session)
    try:
        return window_selftest(session, server, timeout=timeout), mod
    finally:
        server.stop()


def test_window_selftest_ok(session, monkeypatch):
    w = SelftestWindow()
    result, mod = run_selftest(session, monkeypatch, w)
    assert result == {
        "title": "Tab Solver", "has_tab": True,
        "bridge_methods": ["choose_musescore", "choose_scanner", "open_dialog", "open_external", "save_dialog"],
        "bridge_roundtrip": False, "sample_opened": True, "notes_drawn": 12, "ok": True}
    assert w.destroyed
    assert mod.created[0][0] == "Tab Solver"


@pytest.mark.parametrize("override, field, bad", [
    ({"title": "Wrong"}, "title", "Wrong"),
    ({"has_tab": False}, "has_tab", False),
    ({"methods": ["open_dialog"]}, "bridge_methods", ["open_dialog"]),
    ({"methods": ["choose_musescore", "choose_scanner", "open_dialog", "open_external", "save_dialog", "extra"]},
     "bridge_methods", ["choose_musescore", "choose_scanner", "open_dialog", "open_external", "save_dialog", "extra"]),
    ({"roundtrip": {"v": True}}, "bridge_roundtrip", True),
    ({"counts": {"notes": 0, "frets": 0}}, "sample_opened", False),
])
def test_window_selftest_reports_each_failed_check(session, monkeypatch, override, field, bad):
    w = SelftestWindow(**override)
    result, _ = run_selftest(session, monkeypatch, w, timeout=0.3)
    assert result["ok"] is False and result["error"]
    assert result[field] == bad  # the failing fact is reported, not hidden
    assert w.destroyed


def test_window_selftest_keeps_facts_gathered_before_a_timeout(session, monkeypatch):
    w = SelftestWindow(roundtrip=None)  # the bridge call never answers
    result, _ = run_selftest(session, monkeypatch, w, timeout=0.3)
    assert result["ok"] is False and "bridge call to answer" in result["error"]
    assert result["title"] == "Tab Solver" and result["has_tab"] is True
    assert len(result["bridge_methods"]) == 5


def test_window_selftest_uses_one_overall_deadline(session, monkeypatch):
    import time
    w = SelftestWindow(roundtrip=None, counts={"notes": 0, "frets": 0})
    t0 = time.monotonic()
    run_selftest(session, monkeypatch, w, timeout=0.5)
    assert time.monotonic() - t0 < 1.5  # not one timeout per step


def test_window_selftest_times_out_when_page_never_loads(session, monkeypatch):
    w = SelftestWindow(readyState="loading")
    result, _ = run_selftest(session, monkeypatch, w, timeout=0.3)
    assert result["ok"] is False and "timed out" in result["error"]
    assert w.destroyed


def test_window_selftest_reports_start_failure(session, monkeypatch):
    result, _ = run_selftest(session, monkeypatch, SelftestWindow(), start_error=RuntimeError("no webview2"))
    assert result["ok"] is False and "no webview2" in result["error"]


# --- main ------------------------------------------------------------------------

@pytest.fixture
def no_wait(monkeypatch):
    opened = []
    monkeypatch.setattr(app_main, "wait_for_interrupt", lambda: None)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    return opened


def test_main_falls_back_without_webview(no_wait, capsys):
    assert app_main.main(["--no-open"]) == 0
    out = capsys.readouterr().out
    assert "pywebview is not installed; opening in your browser instead." in out
    assert "Tab Solver is running at" in out


def test_main_runs_window_then_cleans_up(monkeypatch, no_wait, capsys):
    monkeypatch.setattr(app_main, "webview_available", lambda: True)
    seen = {}

    def fake_run(session, server, *, debug=False):
        seen.update(session=session, server=server, debug=debug)
    monkeypatch.setattr(app_main, "run_desktop", fake_run)
    assert app_main.main(["--debug"]) == 0
    assert seen["debug"] is True and seen["server"]._stopped
    assert not seen["session"]._work_dir.exists()
    assert no_wait == []  # the browser is not opened
    assert "is running at" not in capsys.readouterr().out


def test_main_browser_flag_skips_window(monkeypatch, no_wait):
    monkeypatch.setattr(app_main, "webview_available", lambda: True)
    monkeypatch.setattr(app_main, "run_desktop", lambda *a, **k: pytest.fail("window opened"))
    assert app_main.main(["--browser", "--no-open"]) == 0


def test_main_cleans_up_when_window_raises(monkeypatch, no_wait, capsys):
    monkeypatch.setattr(app_main, "webview_available", lambda: True)
    monkeypatch.setitem(sys.modules, "webview", make_fake_webview(start_error=RuntimeError("no runtime")))
    made = []
    real = app_main.start_app

    def recording(args):
        made.append(real(args))
        return made[-1]
    monkeypatch.setattr(app_main, "start_app", recording)
    assert app_main.main(["--no-open"]) == 0
    session, server = made[0]
    assert server._stopped and not session._work_dir.exists()
    out = capsys.readouterr().out
    assert "The app window could not be opened; opening in your browser instead." in out
    assert "Tab Solver is running at" in out


def test_main_selftest_writes_json(monkeypatch, tmp_path):
    monkeypatch.setattr(app_main, "webview_available", lambda: True)
    monkeypatch.setattr(app_main, "window_selftest", lambda s, srv: {"ok": True, "title": "Tab Solver"})
    out = tmp_path / "result.json"
    assert app_main.main(["--window-selftest", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {"ok": True, "title": "Tab Solver"}


def test_main_selftest_failure_returns_1(monkeypatch, tmp_path):
    monkeypatch.setattr(app_main, "webview_available", lambda: True)
    monkeypatch.setattr(app_main, "window_selftest", lambda s, srv: {"ok": False, "error": "x"})
    out = tmp_path / "result.json"
    assert app_main.main(["--window-selftest", str(out)]) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["ok"] is False


@pytest.mark.parametrize("flag", ["--window-selftest", "--selftest"])
def test_selftests_report_a_failed_start_as_json(monkeypatch, tmp_path, flag):
    monkeypatch.setattr(app_main, "webview_available", lambda: True)

    def broken(args):
        raise OSError("port trouble")
    monkeypatch.setattr(app_main, "start_app", broken)
    out = tmp_path / "result.json"
    assert app_main.main([flag, str(out)]) == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["ok"] is False and "port trouble" in report["error"]


def test_main_selftest_without_webview(tmp_path):
    out = tmp_path / "result.json"
    assert app_main.main(["--window-selftest", str(out)]) == 1
    assert json.loads(out.read_text(encoding="utf-8")) == {"ok": False, "error": "pywebview is not installed"}


# --- final fix wave, item L ---

def test_session_error_in_the_bridge_is_one_info_line(session, window, caplog, tmp_path):
    bad = tmp_path / "bad.musicxml"
    bad.write_bytes(b"nope")
    window.result = (str(bad),)
    with caplog.at_level(logging.DEBUG, logger="tabapp"):
        r = bridge_for(session, window).save_dialog("text")  # not wrapped: no traceback anywhere
        r2 = bridge_for(session, window).open_dialog()       # wrapped: the session logs one
    assert r == {"error": "Open a piece first."} and r2["error"].startswith("Cannot open bad.musicxml")
    failed = [rec for rec in caplog.records if " failed: " in rec.getMessage()
              and rec.name == "tabapp.desktop"]
    assert [rec.getMessage() for rec in failed] == [
        "save_dialog failed: Open a piece first.", f"open_dialog failed: {r2['error']}"]
    assert all(rec.levelno == logging.INFO and not rec.exc_info for rec in failed)
    assert sum(bool(rec.exc_info) for rec in caplog.records) == 1
