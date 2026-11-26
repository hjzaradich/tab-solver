"""Command line entry point: ``python -m tabapp [FILE] [--browser] [--port N] [--no-open] [--debug]``.

Builds the session and the local server and shows the page in a native window
(``tabapp.desktop``), or in the default browser with ``--browser`` or when pywebview or
its window is unavailable. ``--selftest OUT`` (no window) and ``--window-selftest OUT``
(the real window) write their result as JSON to ``OUT``; the frozen build runs both.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import urllib.request
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from tabapp import __version__
from tabapp.applog import setup_logging
from tabapp.desktop import run_desktop, webview_available, window_selftest
from tabapp.server import AppServer, PortInUseError, make_server
from tabapp.session import EXPORT_FORMATS, Session, SessionError

# Not __name__: under "python -m tabapp" that is "__main__", outside the "tabapp" logger
# that writes app.log, so the start-up line and start-up errors would be lost.
log = logging.getLogger("tabapp")

# MessageBoxW flags: an OK button, the "i" icon, and in front of the browser.
_MB_OK, _MB_ICONINFORMATION, _MB_SETFOREGROUND = 0x0, 0x40, 0x10000
_QUIT_TEXT = "Tab Solver is running in your web browser.\n\nClick OK to quit Tab Solver."


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line (``None`` means ``sys.argv[1:]``)."""
    p = argparse.ArgumentParser(prog="tabapp", description="Tab Solver")
    p.add_argument("file", nargs="?", help="a piece to open at start")
    p.add_argument("--browser", action="store_true", help="show the page in the web browser")
    p.add_argument("--port", type=int, default=0, help="port to listen on (default: any free one)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--selftest", metavar="OUT", help="check the app without a window, write JSON to OUT")
    p.add_argument("--window-selftest", metavar="OUT", help="check the native window, write JSON to OUT")
    p.add_argument("--debug", action="store_true", help="write debug detail to the log")
    return p.parse_args(argv)


def start_app(args: argparse.Namespace) -> tuple[Session, AppServer]:
    """Set up logging, open ``args.file`` if given, and start the server.

    A file that cannot be opened is printed, logged and queued as a notice (so the first
    view shows it even in the windowed exe, which has no console); the app still starts.
    Raises ``PortInUseError`` when ``args.port`` is taken.
    """
    setup_logging(args.debug)
    log.info("Tab Solver %s starting (frozen=%s, python %s)", __version__,
             bool(getattr(sys, "frozen", False)), sys.version.split()[0])
    session = Session()
    try:
        if args.file:
            try:
                session.open_path(Path(args.file))
            except SessionError as e:
                log.warning("could not open %s: %s", args.file, e, exc_info=True)
                print(str(e))
                session.add_notice(str(e))
        server = make_server(session, port=args.port)
        try:
            server.start()
        except BaseException:
            server.stop()
            raise
    except BaseException:
        session.close()
        raise
    return session, server


def wait_for_interrupt() -> None:
    """Block until Ctrl+C."""
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def _quit_message_box() -> None:
    """Show "running in your web browser … Click OK to quit" and block until it is closed."""
    import ctypes  # Windows only; tkinter is left out of the build, so no Tk dialog

    ctypes.windll.user32.MessageBoxW(None, _QUIT_TEXT, "Tab Solver",
                                     _MB_OK | _MB_ICONINFORMATION | _MB_SETFOREGROUND)


def wait_for_quit(no_console: bool) -> None:
    """Block while the page runs in the browser, until the player asks to quit.

    With a console: until Ctrl+C. Without one (the windowed exe on Windows) Ctrl+C can
    never come, so a message box with an OK button is the way to quit instead.
    """
    if no_console and sys.platform == "win32":
        _quit_message_box()
    else:
        wait_for_interrupt()


def _show_window(session: Session, server: AppServer, args: argparse.Namespace) -> bool:
    """Run the native window until it closes; False when it is unavailable (use the browser)."""
    if not webview_available():
        print("pywebview is not installed; opening in your browser instead.")
        return False
    try:
        run_desktop(session, server, debug=args.debug)
    except Exception:
        log.exception("the app window could not be opened")
        print("The app window could not be opened; opening in your browser instead.")
        return False
    return True


def _run_selftest(args: argparse.Namespace) -> int:
    """Run ``window_selftest`` and write its JSON to ``args.window_selftest``; 0 when ok."""
    out = Path(args.window_selftest)
    if not webview_available():
        result = {"ok": False, "error": "pywebview is not installed"}
    else:
        try:
            session, server = start_app(args)
        except Exception as e:
            log.exception("window self-test could not start the app")
            result = {"ok": False, "error": repr(e)}
        else:
            try:
                result = window_selftest(session, server)
            finally:
                server.stop()
                session.close()
    return _report(out, result)


def _report(out: Path, result: dict) -> int:
    """Write a self-test ``result`` to ``out`` and print it; 0 when ok, 1 otherwise.

    Never raises: if ``out`` cannot be written (say its folder is missing) the problem is
    logged and the exit code is 1, because the file is the only channel a windowed exe has.
    """
    try:
        out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    except OSError:
        log.exception("could not write the self-test result to %s", out)
        return 1
    print(json.dumps(result))
    return 0 if result["ok"] else 1


# The self-test talks to its own server: a system proxy setting must never get in the way.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _fetch(server: AppServer, path: str) -> bytes:
    """GET ``path`` from the running server the way the page does (token + Host header)."""
    req = urllib.request.Request(server.url.rstrip("/") + path,
                                 headers={"X-App-Token": server.token})
    with _DIRECT.open(req, timeout=30) as r:
        return r.read()


def _selftest_facts(args: argparse.Namespace) -> dict:
    """Run the app's parts end to end without a window and return the facts."""
    session, server = start_app(args)
    try:
        session.open_sample()
        page = _fetch(server, "/")
        state = json.loads(_fetch(server, "/api/state"))
        for fmt in EXPORT_FORMATS:
            session.export(fmt)
        stats = state["score"]["stats"]
        return {"ok": True, "version": __version__, "notes": stats["notes"],
                "placed": stats["placed"], "flags": len(state["score"]["flags"]),
                "page_bytes": len(page), "frozen": bool(getattr(sys, "frozen", False)),
                "webview": webview_available()}
    finally:
        server.stop()
        session.close()


def _run_headless_selftest(args: argparse.Namespace) -> int:
    """Write the ``--selftest`` JSON to ``args.selftest``; 0 when ok, 1 on any exception."""
    try:
        result = _selftest_facts(args)
    except Exception as e:
        log.exception("self-test failed")
        result = {"ok": False, "error": repr(e)}
    return _report(Path(args.selftest), result)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the app; returns the process exit code."""
    # A windowed exe has no console, so its standard streams are None. Noted before they
    # are replaced below, after which this could no longer be told.
    no_console = sys.stdout is None
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    args = parse_args(argv)
    if args.selftest:
        return _run_headless_selftest(args)
    if args.window_selftest:
        return _run_selftest(args)
    try:
        session, server = start_app(args)
    except PortInUseError as e:
        print(f"Port {e.port} is already in use.")
        return 1
    except (OSError, OverflowError) as e:  # a bad or forbidden port
        print(f"Could not start on port {args.port}: {getattr(e, 'strerror', None) or e}")
        return 1
    try:
        if not args.browser and _show_window(session, server, args):
            return 0
        print(f"Tab Solver is running at {server.url}")
        if not args.no_open:
            webbrowser.open(server.url)
        wait_for_quit(no_console)
    finally:
        server.stop()
        session.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
