"""Native window: the pywebview window and the bridge that gives the page file dialogs.

Responsibilities: create the "Tab Solver" window on the local server's URL, expose five
native actions to the page (open, save, choose the scanner, choose MuseScore, open the
Audiveris or MuseScore download page) through ``Bridge``, and check the real window works
(``window_selftest``).

``webview`` is imported only inside ``webview_available``, ``run_desktop`` and
``window_selftest`` so the rest of the app, and every test, runs without it.

Paths only ever travel Python-side: the page asks the bridge, the bridge shows a native
dialog and hands the chosen path straight to the ``Session``. The page never sees a path
except the one it is told was saved.
"""

from __future__ import annotations

import functools
import logging
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from tabapp.musescore import MUSESCORE_URL
from tabapp.project import PROJECT_SUFFIX
from tabapp.scan import AUDIVERIS_URL, ENGINE_NAMES, HOMR_URL, SCAN_SUFFIXES
from tabapp.server import AppServer
from tabapp.session import Session, SessionError

log = logging.getLogger(__name__)

WINDOW_TITLE = "Tab Solver"
WINDOW_SIZE = (1280, 820)
WINDOW_MIN_SIZE = (900, 600)
GENERIC_ERROR = "Something went wrong. Details are in the log."

_OPEN_TYPES = (
    "Music and scans (*.musicxml;*.xml;*.mxl;*" + PROJECT_SUFFIX + ";"
    + ";".join("*" + s for s in SCAN_SUFFIXES) + ")",
    "All files (*.*)",
)
# pywebview accepts only "Description (*.ext;*.ext)" filters: a file name inside is rejected.
_PROGRAM_TYPES = ("Programs (*.exe)", "All files (*.*)")
_SAVE_LABELS = {".txt": "Text", ".musicxml": "MusicXML", ".tabproj": "Tab Solver project"}
_BRIDGE_METHODS = ("choose_musescore", "choose_scanner", "open_dialog", "open_external", "save_dialog")
# The only pages open_external may open: the three programs' own pages.
_EXTERNAL_URLS = frozenset({AUDIVERIS_URL, HOMR_URL, MUSESCORE_URL})


def webview_available() -> bool:
    """True when pywebview can be imported."""
    try:
        import webview  # noqa: F401
    except Exception:  # a broken install is as good as a missing one
        return False
    return True


def _first_path(result: object) -> Path | None:
    """The path a file dialog returned, or None when it was cancelled.

    pywebview gives ``None``, an empty or non-empty tuple/list of strings, or (for SAVE)
    a plain string depending on version and dialog type.
    """
    if not result:
        return None
    if isinstance(result, (tuple, list)):
        result = result[0]
    return Path(str(result)) if result else None


def _contained(method: Callable) -> Callable:
    """Make a bridge method never raise into JavaScript: errors become ``{"error": msg}``."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except SessionError as e:
            # One line, no traceback: the session already logged a wrapped error with its own.
            log.info("%s failed: %s", method.__name__, e)
            return {"error": str(e)}
        except Exception:
            log.exception("unexpected error in bridge.%s", method.__name__)
            return {"error": GENERIC_ERROR}

    return wrapper


class Bridge:
    """What the page may ask of the desktop: native dialogs and two external links.

    pywebview calls these on worker threads (``Session`` is thread-safe) and exposes every
    public attribute to JavaScript, so state lives in ``_``-prefixed attributes.
    """

    def __init__(self, session: Session, window_getter: Callable[[], object]) -> None:
        self._session = session
        self._window_getter = window_getter

    def _dialog(self, kind: str, **kwargs) -> Path | None:
        """Show a native dialog (``kind`` is "OPEN" or "SAVE"); the chosen path or None."""
        import webview  # lazy: tests and browser mode never need it

        # 6.x has webview.FileDialog; 5.x had the module-level *_DIALOG constants.
        dialog = getattr(webview, "FileDialog", None)
        constant = getattr(dialog, kind) if dialog is not None else getattr(webview, kind + "_DIALOG")
        return _first_path(self._window_getter().create_file_dialog(constant, **kwargs))

    @_contained
    def open_dialog(self) -> dict | None:
        """Choose a file and open it: the new view, None when cancelled, or ``{"error"}``."""
        path = self._dialog("OPEN", allow_multiple=False, file_types=_OPEN_TYPES)
        return None if path is None else self._session.open_path(path)

    @_contained
    def save_dialog(self, fmt: str) -> dict:
        """Export the open piece as ``fmt`` to a chosen file: ``{"saved"}``, ``{"cancelled"}`` or ``{"error"}``."""
        # Asking for the name first makes "Open a piece first." appear before any dialog.
        name, _ = self._session.export(fmt)
        label = _SAVE_LABELS.get(Path(name).suffix.lower(), "Export")
        types = (f"{label} (*{Path(name).suffix})", "All files (*.*)")
        path = self._dialog("SAVE", save_filename=name, file_types=types)
        if path is None:
            return {"cancelled": True}
        self._session.export_to(fmt, path)
        return {"saved": str(path)}

    @_contained
    def choose_scanner(self, engine: str = "audiveris") -> dict | None:
        """Choose where the scanning program ``engine`` ("homr" or "audiveris") is: the new
        view, None when cancelled, or ``{"error"}``."""
        if not isinstance(engine, str) or engine not in ENGINE_NAMES:  # before any dialog opens
            raise SessionError("That scanner is not known.")
        path = self._dialog("OPEN", allow_multiple=False, file_types=_PROGRAM_TYPES)
        return None if path is None else self._session.set_scanner_path(engine, str(path))

    @_contained
    def choose_musescore(self) -> dict | None:
        """Choose the MuseScore program: the new view, None when cancelled, or ``{"error"}``."""
        path = self._dialog("OPEN", allow_multiple=False, file_types=_PROGRAM_TYPES)
        return None if path is None else self._session.set_musescore_path(str(path))

    @_contained
    def open_external(self, url: str) -> bool:
        """Open ``url`` in the web browser; only the Audiveris, homr and MuseScore pages are allowed."""
        if url not in _EXTERNAL_URLS:
            log.warning("refused to open external URL %r", url)
            return False
        return bool(webbrowser.open(url))


def _create_window(webview, session: Session, server: AppServer):
    """Create the app window (not yet shown) with its bridge; shared by app and self-test."""
    holder: list = []
    bridge = Bridge(session, lambda: holder[0])  # lazy: the window does not exist yet
    # Downloads stay off (webview.settings["ALLOW_DOWNLOADS"]): exports go through save_dialog.
    window = webview.create_window(
        WINDOW_TITLE, server.url, js_api=bridge,
        width=WINDOW_SIZE[0], height=WINDOW_SIZE[1], min_size=WINDOW_MIN_SIZE)
    holder.append(window)
    return window


def run_desktop(session: Session, server: AppServer, *, debug: bool = False) -> None:
    """Show the app in a native window; blocks until it is closed (main thread only)."""
    import webview

    window = _create_window(webview, session, server)
    window.events.closed += lambda *a: log.info("window closed")
    log.info("opening window on %s", server.url)
    webview.start(debug=debug)


# --- self-test -------------------------------------------------------------

_JS_BRIDGE_METHODS = (
    "(window.pywebview && window.pywebview.api) ? Object.keys(window.pywebview.api)"
    ".filter(function (k) { return typeof window.pywebview.api[k] === 'function'; }).sort() : null")
_JS_START_ROUNDTRIP = (
    "window.__roundtrip = null; "
    "window.pywebview.api.open_external('not-allowed').then(function (v) { window.__roundtrip = {v: v}; }); true")
_JS_NOTES = (
    "(function () { var n = Array.prototype.slice.call(document.querySelectorAll('#tab [data-note-id]')); "
    "return {notes: n.length, frets: n.filter(function (e) { return /[0-9]/.test(e.textContent); }).length}; })()")


def _poll(fn: Callable[[], object], deadline: float, what: str, interval: float = 0.1):
    """Call ``fn`` until it returns something truthy; TimeoutError naming ``what`` at ``deadline``.

    ``deadline`` is a ``time.monotonic()`` value shared by the whole self-test.
    """
    while True:
        value = fn()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError(f"timed out waiting for {what}")
        time.sleep(interval)


def _gather(window, deadline: float, info: dict) -> None:
    """Probe the loaded page through ``window.evaluate_js``, filling ``info`` as facts arrive.

    Facts gathered before a failure stay in ``info``.
    """
    ev = window.evaluate_js
    _poll(lambda: ev("document.readyState") == "complete", deadline, "the page to load")
    info["title"] = ev("document.title")
    info["has_tab"] = bool(ev("document.getElementById('tab') !== null"))
    info["bridge_methods"] = _poll(lambda: ev(_JS_BRIDGE_METHODS), deadline, "the bridge")
    ev(_JS_START_ROUNDTRIP)
    answer = _poll(lambda: ev("window.__roundtrip"), deadline, "the bridge call to answer")
    info["bridge_roundtrip"] = answer["v"]
    ev("document.getElementById('sample-button').click(); true")
    info["sample_opened"], info["notes_drawn"] = False, 0

    def drawn() -> bool:
        counts = ev(_JS_NOTES) or {}
        info["notes_drawn"] = counts.get("notes", 0)
        info["sample_opened"] = counts.get("frets", 0) > 0
        return info["sample_opened"]

    try:
        _poll(drawn, deadline, "the sample piece to be drawn")
    except TimeoutError:
        pass  # reported as sample_opened False, which fails the check below


def _selftest_ok(info: dict) -> bool:
    """Whether the gathered facts show a working window."""
    return (info.get("title") == WINDOW_TITLE and info.get("has_tab") is True
            and sorted(info.get("bridge_methods") or ()) == sorted(_BRIDGE_METHODS)
            and info.get("bridge_roundtrip") is False and info.get("sample_opened") is True)


def window_selftest(session: Session, server: AppServer, timeout: float = 30.0) -> dict:
    """Open the real window, check the page and bridge work inside it, close it.

    Returns the facts gathered (``title``, ``has_tab``, ``bridge_methods``,
    ``bridge_roundtrip``, ``sample_opened``, ``notes_drawn``; those reached before a
    failure are kept) within ``timeout`` seconds in total, plus ``ok`` and, on
    failure, ``error``. It never raises.
    """
    result: dict = {}
    # One deadline for the whole test, so a slow step cannot stretch it step by step.
    deadline = time.monotonic() + timeout
    try:
        import webview

        window = _create_window(webview, session, server)

        def probe() -> None:
            try:
                _gather(window, deadline, result)
            except Exception as e:
                log.exception("window self-test failed")
                result["error"] = f"{type(e).__name__}: {e}"
            finally:
                try:
                    window.destroy()
                except Exception:
                    log.exception("could not close the self-test window")

        webview.start(probe)
    except Exception as e:
        log.exception("window self-test could not run")
        result.setdefault("error", f"{type(e).__name__}: {e}")
    result["ok"] = "error" not in result and _selftest_ok(result)
    if not result["ok"] and "error" not in result:
        result["error"] = "the window did not behave as expected"
    return result
