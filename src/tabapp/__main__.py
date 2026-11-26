"""Command line entry point: ``python -m tabapp [FILE] [--browser] [--port N] [--no-open] [--debug]``.

Builds the session and the local server and shows the page in a native window
(``tabapp.desktop``), or in the default browser with ``--browser`` or when pywebview or
its window is unavailable. ``--window-selftest OUT`` checks the real window and writes
the result as JSON to ``OUT``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from tabapp.applog import setup_logging
from tabapp.desktop import run_desktop, webview_available, window_selftest
from tabapp.server import AppServer, PortInUseError, make_server
from tabapp.session import Session, SessionError

log = logging.getLogger(__name__)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line (``None`` means ``sys.argv[1:]``)."""
    p = argparse.ArgumentParser(prog="tabapp", description="Tab Solver")
    p.add_argument("file", nargs="?", help="a piece to open at start")
    p.add_argument("--browser", action="store_true", help="show the page in the web browser")
    p.add_argument("--port", type=int, default=0, help="port to listen on (default: any free one)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--window-selftest", metavar="OUT", help="check the native window, write JSON to OUT")
    p.add_argument("--debug", action="store_true", help="write debug detail to the log")
    return p.parse_args(argv)


def start_app(args: argparse.Namespace) -> tuple[Session, AppServer]:
    """Set up logging, open ``args.file`` if given, and start the server.

    A file that cannot be opened is printed and logged; the app still starts.
    Raises ``PortInUseError`` when ``args.port`` is taken.
    """
    setup_logging(args.debug)
    session = Session()
    try:
        if args.file:
            try:
                session.open_path(Path(args.file))
            except SessionError as e:
                log.warning("could not open %s: %s", args.file, e, exc_info=True)
                print(str(e))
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
        session, server = start_app(args)
        try:
            result = window_selftest(session, server)
        finally:
            server.stop()
            session.close()
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))
    return 0 if result["ok"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Run the app; returns the process exit code."""
    # A windowed exe has no console, so its standard streams are None.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    args = parse_args(argv)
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
        wait_for_interrupt()
    finally:
        server.stop()
        session.close()
    return 0

if __name__ == "__main__":
    sys.exit(main())
