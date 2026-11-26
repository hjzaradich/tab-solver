import io
import sys
import urllib.request
import webbrowser
from pathlib import Path

import pytest

from tabapp import __main__ as app_main
from tabapp.__main__ import main, parse_args, start_app
from tabapp.server import make_server
from tabapp.session import Session

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
# Captured at import, before conftest's safety net replaces it for every test.
_REAL_QUIT_BOX = app_main._quit_message_box


def test_parse_args_defaults_and_flags():
    a = parse_args([])
    assert (a.file, a.browser, a.port, a.no_open, a.debug) == (None, False, 0, False, False)
    a = parse_args(["x.musicxml", "--browser", "--port", "5000", "--no-open", "--debug"])
    assert (a.file, a.browser, a.port, a.no_open, a.debug) == ("x.musicxml", True, 5000, True, True)


def test_start_app_opens_file_and_serves(tmp_path):
    session, server = start_app(parse_args([str(STUDY), "--no-open"]))
    try:
        with urllib.request.urlopen(server.url) as r:
            assert r.status == 200
            assert server.token in r.read().decode("utf-8")
        assert session.view()["document"]["name"] == "study.musicxml"
    finally:
        server.stop()
        session.close()


def test_start_app_without_file(tmp_path):
    session, server = start_app(parse_args(["--no-open"]))
    try:
        assert session.view()["document"] is None
    finally:
        server.stop()
        session.close()


def test_start_app_survives_bad_file(tmp_path, capsys):
    session, server = start_app(parse_args([str(tmp_path / "missing.musicxml"), "--no-open"]))
    try:
        assert "Cannot open" in capsys.readouterr().out
        assert session.view()["document"] is None
        with urllib.request.urlopen(server.url) as r:
            assert r.status == 200
    finally:
        server.stop()
        session.close()


@pytest.fixture
def no_wait(monkeypatch):
    opened = []
    monkeypatch.setattr(app_main, "wait_for_interrupt", lambda: None)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    return opened


def test_main_prints_url_opens_browser_and_returns_0(no_wait, capsys):
    assert main(["--browser"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Tab Solver is running at http://127.0.0.1:")
    assert no_wait == [out.split(" at ", 1)[1].strip()]


def test_main_no_open_and_browser_flag(no_wait, capsys):
    assert main(["--no-open", "--browser"]) == 0
    assert no_wait == []
    assert main(["--browser"]) == 0
    assert len(no_wait) == 1


def test_main_stops_server_and_closes_session(no_wait, monkeypatch, capsys):
    seen = {}

    def waiting():
        seen["url"] = capsys.readouterr().out.split(" at ", 1)[1].strip()
        with urllib.request.urlopen(seen["url"]) as r:
            assert r.status == 200
    monkeypatch.setattr(app_main, "wait_for_interrupt", waiting)
    real_start = app_main.start_app

    def recording(args):
        seen["session"], server = real_start(args)
        return seen["session"], server
    monkeypatch.setattr(app_main, "start_app", recording)
    assert main(["--no-open", "--browser"]) == 0
    with pytest.raises(OSError):
        urllib.request.urlopen(seen["url"], timeout=2)
    assert not seen["session"]._work_dir.exists()


def test_main_stops_even_when_interrupted_with_error(monkeypatch):
    stopped = []
    real = app_main.AppServer.stop
    monkeypatch.setattr(app_main.AppServer, "stop", lambda self: (stopped.append(1), real(self)))
    monkeypatch.setattr(app_main, "wait_for_interrupt", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        main(["--no-open", "--browser"])
    assert stopped


def test_main_reports_busy_port(no_wait, capsys):
    session = Session()
    blocker = make_server(session)
    blocker.start()
    try:
        assert main(["--no-open", "--browser", "--port", str(blocker.port)]) == 1
        assert capsys.readouterr().out.strip() == f"Port {blocker.port} is already in use."
    finally:
        blocker.stop()
        session.close()


def test_main_works_without_standard_streams(no_wait, monkeypatch):
    monkeypatch.setattr(app_main, "_quit_message_box", lambda: None)  # no console: the quit box
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert main(["--no-open", "--browser"]) == 0
    assert isinstance(sys.stdout, io.TextIOBase) and isinstance(sys.stderr, io.TextIOBase)
    sys.stdout.close()
    sys.stderr.close()


def test_wait_for_interrupt_returns_on_ctrl_c(monkeypatch):
    def interrupt(_):
        raise KeyboardInterrupt
    monkeypatch.setattr(app_main.time, "sleep", interrupt)
    app_main.wait_for_interrupt()


@pytest.mark.parametrize("port", ["70000", "-1"])
def test_main_reports_bad_port(no_wait, capsys, port):
    assert main(["--no-open", "--browser", "--port", port]) == 1
    out = capsys.readouterr().out
    assert out.startswith(f"Could not start on port {port}:") and "already in use" not in out


def test_start_app_stops_server_when_start_fails(monkeypatch):
    made = []
    real = app_main.make_server

    def tracking(session, **kw):
        server = real(session, **kw)
        made.append((session, server))
        return server
    monkeypatch.setattr(app_main, "make_server", tracking)
    monkeypatch.setattr(app_main.AppServer, "start", lambda self: (_ for _ in ()).throw(RuntimeError("no")))
    with pytest.raises(RuntimeError):
        start_app(parse_args(["--no-open"]))
    session, server = made[0]
    assert server._stopped
    assert not session._work_dir.exists()


# --- final fix wave ---

def _close_log_handlers():
    import logging

    logger = logging.getLogger("tabapp")
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()


def test_wait_for_quit_with_a_console_waits_for_ctrl_c(monkeypatch):
    # Item E: unchanged behaviour when there is a console.
    calls = []
    monkeypatch.setattr(app_main, "wait_for_interrupt", lambda: calls.append("ctrl-c"))
    monkeypatch.setattr(app_main, "_quit_message_box", lambda: calls.append("box"))
    app_main.wait_for_quit(False)
    assert calls == ["ctrl-c"]


def test_wait_for_quit_without_a_console_shows_a_message_box(monkeypatch):
    calls = []
    monkeypatch.setattr(app_main, "wait_for_interrupt", lambda: calls.append("ctrl-c"))
    monkeypatch.setattr(app_main, "_quit_message_box", lambda: calls.append("box"))
    monkeypatch.setattr(app_main.sys, "platform", "win32")
    app_main.wait_for_quit(True)
    assert calls == ["box"]


def test_quit_message_box_text_and_flags(monkeypatch):
    import ctypes

    seen = []

    class User32:
        def MessageBoxW(self, *args):  # noqa: N802 (Windows API name)
            seen.append(args)
            return 1

    class WinDll:
        user32 = User32()

    monkeypatch.setattr(ctypes, "windll", WinDll(), raising=False)
    _REAL_QUIT_BOX()
    assert seen == [(None, "Tab Solver is running in your web browser.\n\nClick OK to quit Tab Solver.",
                     "Tab Solver", 0x0 | 0x40 | 0x10000)]


def test_main_without_console_waits_on_the_message_box(no_wait, monkeypatch):
    # The streams are replaced at the top of main(); "no console" must be noted before that.
    seen = []
    monkeypatch.setattr(app_main, "wait_for_quit", seen.append)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        assert main(["--no-open", "--browser"]) == 0
    finally:
        sys.stdout.close()
        sys.stderr.close()
    assert seen == [True]


def test_main_with_console_waits_for_ctrl_c(no_wait, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(app_main, "wait_for_quit", seen.append)
    assert main(["--no-open", "--browser"]) == 0
    assert seen == [False]


def test_start_app_shows_a_bad_file_as_a_notice(tmp_path, capsys, caplog):
    # Item J: the windowed exe has no console, so the reason must reach the page.
    with caplog.at_level("WARNING", logger="tabapp"):
        session, server = start_app(parse_args([str(tmp_path / "missing.musicxml"), "--no-open"]))
    try:
        message = "Cannot open missing.musicxml: the file does not exist."
        assert session.view()["notices"] == [message]
        assert session.view()["notices"] == []
        assert message in capsys.readouterr().out
        assert message in caplog.text
    finally:
        server.stop()
        session.close()
        _close_log_handlers()


def test_start_up_line_reaches_app_log_when_run_as_main(monkeypatch, tmp_path):
    # Item M: under "python -m tabapp" the module is named "__main__"; its logger must
    # still be the "tabapp" one that writes app.log.
    import runpy

    monkeypatch.delitem(sys.modules, "tabapp.__main__")  # run fresh, as python -m does
    out = tmp_path / "selftest.json"
    monkeypatch.setattr(sys, "argv", ["tabapp", "--selftest", str(out)])
    try:
        with pytest.raises(SystemExit) as e:
            runpy.run_module("tabapp", run_name="__main__")
        log = (tmp_path / "home" / "logs" / "app.log").read_text(encoding="utf-8")
    finally:
        _close_log_handlers()
    assert e.value.code == 0
    assert "INFO tabapp: Tab Solver " in log and " starting (frozen=" in log
