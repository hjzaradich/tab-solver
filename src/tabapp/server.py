"""Local HTTP server: serves the page from ``web_dir()`` and exposes a ``Session`` as JSON.

Responsibilities: bind 127.0.0.1 only, check the per-run token and Host header on every
``/api/`` request, turn requests into ``Session`` calls and ``SessionError`` into 400
replies (logged as one INFO line). It decides nothing about music; every reply body comes from the session.

To add a command: write a ``_cmd_*`` method on ``_Handler`` that returns the JSON reply
(a dict) and add one ``(method, path)`` entry to ``ROUTES``.
"""

from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlsplit

from tabapp.resources import web_dir
from tabapp.session import Session, SessionError, StaleError

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_JSON_BYTES = 1024 * 1024
TOKEN_HEADER = "X-App-Token"

#: (method, path) -> name of the _Handler method that serves it. Static files are not listed.
ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/api/state"): "_cmd_state",
    ("GET", "/api/scan"): "_cmd_scan",
    ("POST", "/api/open"): "_cmd_open",
    ("POST", "/api/open-sample"): "_cmd_open_sample",
    ("POST", "/api/instrument"): "_cmd_instrument",
    ("POST", "/api/pin"): "_cmd_pin",
    ("POST", "/api/unpin"): "_cmd_unpin",
    ("POST", "/api/clear-pins"): "_cmd_clear_pins",
    ("POST", "/api/display"): "_cmd_display",
    ("POST", "/api/scan-engine"): "_cmd_scan_engine",
    ("POST", "/api/edit"): "_cmd_edit",
    ("POST", "/api/undo"): "_cmd_undo",
    ("POST", "/api/redo"): "_cmd_redo",
    ("GET", "/api/external"): "_cmd_external",
    ("POST", "/api/external/start"): "_cmd_external_start",
    ("POST", "/api/external/load"): "_cmd_external_load",
    ("POST", "/api/external/end"): "_cmd_external_end",
    ("GET", "/api/export"): "_cmd_export",
    ("GET", "/api/original"): "_cmd_original",
}

# Only downloads may carry the token in the query string: the browser fetches them
# through a link, which cannot add a header.
_QUERY_TOKEN_PATHS = {"/api/export", "/api/original"}

_STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}
_ORIGINAL_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".bmp": "image/bmp",
}
_EXPORT_TYPES = {
    ".txt": "text/plain; charset=utf-8",
    ".musicxml": "application/vnd.recordare.musicxml+xml",
}
_CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        "frame-src 'self'; object-src 'none'; base-uri 'none'")

_BAD_REQUEST = "Bad request."


def _strip_query(text: str) -> str:
    """Remove any query string from a logged request line like ``GET /x?token=t HTTP/1.1``."""
    return " ".join(w.split("?", 1)[0] for w in text.split(" "))


class PortInUseError(OSError):
    """The requested port is already taken by another program."""

    def __init__(self, port: int) -> None:
        super().__init__(f"Port {port} is already in use.")
        self.port = port


class _HttpError(Exception):
    """Raised inside a handler to send an error reply with ``status`` and ``message``."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class _Httpd(ThreadingHTTPServer):
    """ThreadingHTTPServer that carries what the handler needs."""

    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second server share a busy port; refuse that.
    allow_reuse_address = False

    def __init__(self, port: int, session: Session, token: str) -> None:
        self.session = session
        self.token = token
        super().__init__(("127.0.0.1", port), _Handler)
        self.port = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}


class _Handler(BaseHTTPRequestHandler):
    """One request: check access, find the route, run it, write the reply."""

    server: _Httpd
    # Seconds a client may stall on a read; without it a stalled client holds a thread forever.
    timeout = 15

    # --- plumbing ---

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 (stdlib name)
        """Log to the "tabapp" logger at DEBUG; stderr may not exist in the windowed exe."""
        # The request line may carry ?token=..., so queries are cut before logging.
        log.debug("%s %s", self.address_string(), _strip_query(format % args))

    def _dispatch(self) -> None:
        """Common entry for every HTTP method."""
        try:
            split = urlsplit(self.path)
            path = split.path
            self._query = parse_qs(split.query)
            self._body = b""
            if path.startswith("/api/"):
                self._check_access(path)
                result = self._run_api(path)
                if result is not None:  # downloads write their own reply
                    self._reply_json(200, result)
            elif self.command == "GET":
                # Decided on the decoded name, so "/index%2Ehtml" is checked like "/index.html".
                name = self._static_name(path)
                if name is not None and PurePosixPath(name).suffix.lower() == ".html":
                    self._check_host()  # the page holds the token: keep rebinding origins out
                self._serve_static(path)
            else:
                # Known static file with the wrong method is 405, anything else 404.
                raise (_HttpError(405, "Method not allowed.") if self._is_static(path)
                       else _HttpError(404, "Not found."))
        except _HttpError as e:
            if e.status == 413:
                self.close_connection = True  # the unread body must not be parsed as a request
            self._reply_json(e.status, {"error": e.message})
        except SessionError as e:
            # One line, no traceback: the session already logged a wrapped error with its own.
            log.info("request failed: %s", e)
            # 409 for a command made for another version of the music, so the page fetches
            # the state again; every other refusal is a 400.
            self._reply_json(409 if isinstance(e, StaleError) else 400, {"error": str(e)})
        except Exception:
            log.exception("unexpected error in %s %s", self.command, urlsplit(self.path).path)
            self._reply_json(500, {"error": "Something went wrong. Details are in the log."})

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _dispatch

    def _check_access(self, path: str) -> None:
        """403 unless the Host header and the token are right (checked before routing)."""
        self._check_host()
        supplied = self.headers.get(TOKEN_HEADER)
        if supplied is None and path in _QUERY_TOKEN_PATHS:
            supplied = (self._query.get("token") or [None])[0]
        # Bytes, because compare_digest rejects non-ASCII str.
        token_ok = supplied is not None and hmac.compare_digest(
            supplied.encode("utf-8"), self.server.token.encode("utf-8"))
        if not token_ok:
            raise _HttpError(403, "Forbidden")

    def _check_host(self) -> None:
        """403 unless the Host header names this server on 127.0.0.1 or localhost."""
        if (self.headers.get("Host") or "").lower() not in self.server.allowed_hosts:
            raise _HttpError(403, "Forbidden")

    def _run_api(self, path: str) -> dict | None:
        """Find the route for the current method and run it; returns the JSON reply."""
        name = ROUTES.get((self.command, path))
        if name is None:
            if any(p == path for _, p in ROUTES):
                raise _HttpError(405, "Method not allowed.")
            raise _HttpError(404, "Not found.")
        if self.command == "POST":
            self._body = self._read_body(MAX_UPLOAD_BYTES if path == "/api/open" else MAX_JSON_BYTES)
        return getattr(self, name)()

    def _read_body(self, limit: int) -> bytes:
        """Read exactly Content-Length bytes; above ``limit`` nothing is read.

        An upload over the limit is 413; a JSON body over it is a plain 400.
        """
        raw = self.headers.get("Content-Length")
        if raw is None:
            if self.headers.get("Transfer-Encoding"):  # chunked bodies are not supported
                raise _HttpError(400, _BAD_REQUEST)
            return b""
        if not raw.strip().isdigit():
            raise _HttpError(400, _BAD_REQUEST)
        length = int(raw)
        if length > limit:
            if limit == MAX_UPLOAD_BYTES:
                raise _HttpError(413, "That file is too large.")
            self.close_connection = True
            raise _HttpError(400, _BAD_REQUEST)
        body = self.rfile.read(length)
        if len(body) != length:  # the client hung up early; never act on half a file
            self.close_connection = True
            raise _HttpError(400, _BAD_REQUEST)
        return body

    def _json_fields(self, *keys: str) -> list:
        """The values of ``keys`` from the JSON object body; 400 when it is not one or lacks a key."""
        data = self._json_body()
        if any(k not in data for k in keys):
            raise _HttpError(400, _BAD_REQUEST)
        return [data[k] for k in keys]

    def _json_body(self) -> dict:
        """The request body as a JSON object, else 400."""
        try:
            data = json.loads(self._body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):  # RecursionError: deep nesting
            raise _HttpError(400, _BAD_REQUEST) from None
        if not isinstance(data, dict):
            raise _HttpError(400, _BAD_REQUEST)
        return data

    # --- replies ---

    def _send(self, status: int, body: bytes, content_type: str,
              extra: dict[str, str] | None = None) -> None:
        """Write a complete reply with the headers every reply carries."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", _CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _reply_json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    # --- static files ---

    @staticmethod
    def _static_name(path: str) -> str | None:
        """The file name a static path asks for, or None if it is not a servable plain name."""
        name = "index.html" if path == "/" else unquote(path[1:])
        # Only files directly inside web_dir(): no separators, no hidden or parent names.
        # ":" would make a Windows drive-relative path ("C:x") or an NTFS stream ("a::$DATA").
        if not name or any(c in name for c in "/\\:\0") or name.startswith("."):
            return None
        if PurePosixPath(name).suffix.lower() not in _STATIC_TYPES:
            return None
        return name

    def _is_static(self, path: str) -> bool:
        name = self._static_name(path)
        return name is not None and (web_dir() / name).is_file()

    def _serve_static(self, path: str) -> None:
        name = self._static_name(path)
        file = web_dir() / name if name else None
        if file is None or not file.is_file() or file.resolve().parent != web_dir().resolve():
            raise _HttpError(404, "Not found.")
        body = file.read_bytes()
        suffix = file.suffix.lower()
        if suffix == ".html":
            # The page reads the token from its meta tag and sends it with every request.
            body = body.replace(b"{{TOKEN}}", self.server.token.encode("ascii"))
        self._send(200, body, _STATIC_TYPES[suffix])

    # --- commands (listed in ROUTES) ---

    def _cmd_state(self) -> dict:
        return self.server.session.view()

    def _cmd_scan(self) -> dict:
        return self.server.session.scan_status()

    def _cmd_open(self) -> dict:
        name = (self._query.get("name") or [""])[0]
        # Belt and braces: Session never uses the name as a path, but keep only a base name.
        name = name.replace("\\", "/").rsplit("/", 1)[-1]
        if not name:
            raise _HttpError(400, _BAD_REQUEST)
        return self.server.session.open_bytes(name, self._body)

    def _cmd_open_sample(self) -> dict:
        return self.server.session.open_sample()

    def _cmd_instrument(self) -> dict:
        return self.server.session.set_instrument(self._json_body())

    def _revision(self) -> object:
        """The ``revision`` a command names (the document.revision the page last drew), or
        None; an empty body names none. The session refuses a stale one."""
        if not self._body.strip():
            return None
        return self._json_body().get("revision")

    def _cmd_pin(self) -> dict:
        # Non-integers are rejected by Session (a 400), so they are not checked here.
        note_id, string, fret = self._json_fields("note_id", "string", "fret")
        return self.server.session.pin(note_id, string, fret, revision=self._revision())

    def _cmd_unpin(self) -> dict:
        (note_id,) = self._json_fields("note_id")
        return self.server.session.unpin(note_id, revision=self._revision())

    def _cmd_clear_pins(self) -> dict:
        return self.server.session.clear_pins(revision=self._revision())

    def _cmd_display(self) -> dict:
        # The session checks the values (a 400 with a sentence); only "is it an object" is ours.
        return self.server.session.set_display(self._json_body())

    def _cmd_scan_engine(self) -> dict:
        # Only the choice of program travels here, never its location (see Bridge.choose_scanner).
        # WHY not "/api/scanner": that name stays unrouted, so nothing can mistake it for a way
        # to send a path.
        (engine,) = self._json_fields("engine")
        return self.server.session.set_scan_engine(engine)

    def _cmd_edit(self) -> dict:
        # The session checks every field of the correction (a 400 with a sentence).
        data = self._json_body()
        revision = data.pop("revision", None)
        return self.server.session.edit(data, revision=revision)

    def _cmd_undo(self) -> dict:
        return self.server.session.undo(revision=self._revision())

    def _cmd_redo(self) -> dict:
        return self.server.session.redo(revision=self._revision())

    # The MuseScore hand-off: no route takes a path; the files are the session's own.

    def _cmd_external(self) -> dict:
        return self.server.session.external_status()

    def _cmd_external_start(self) -> dict:
        return self.server.session.start_external_edit()

    def _cmd_external_load(self) -> dict:
        return self.server.session.load_external_edit(revision=self._revision())

    def _cmd_external_end(self) -> dict:
        return self.server.session.end_external_edit()

    def _cmd_export(self) -> None:
        fmt = (self._query.get("format") or [""])[0]
        name, content = self.server.session.export(fmt)
        ctype = _EXPORT_TYPES.get(PurePosixPath(name).suffix.lower(), "application/octet-stream")
        disposition = "attachment; filename*=UTF-8''" + quote(name, safe="")
        self._send(200, content, ctype, {"Content-Disposition": disposition})

    def _cmd_original(self) -> None:
        path = self.server.session.original_path()
        try:
            body = path.read_bytes() if path is not None else None
        except OSError:
            body = None
        if body is None:
            raise _HttpError(404, "Not found.")
        ctype = _ORIGINAL_TYPES.get(path.suffix.lower(), "application/octet-stream")
        self._send(200, body, ctype, {"Content-Disposition": "inline"})


class AppServer:
    """A local server for one ``Session``: ``start()`` serves, ``stop()`` shuts down."""

    #: Seconds between ``serve_forever``'s shutdown checks. WHY small: ``stop()`` waits up to
    #: one interval, and the library default (0.5 s) made every start/stop cost half a second.
    POLL_INTERVAL = 0.05

    def __init__(self, httpd: _Httpd, token: str) -> None:
        self._httpd = httpd
        self._thread: threading.Thread | None = None
        self._stopped = False
        self.token = token
        self.port: int = httpd.port
        self.url = f"http://127.0.0.1:{self.port}/"

    def start(self) -> None:
        """Serve requests in a daemon thread; returns at once."""
        if self._thread is None and not self._stopped:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever, kwargs={"poll_interval": self.POLL_INTERVAL},
                name="tabapp-http", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Stop serving and close the socket. Safe to call twice, or without ``start``."""
        if self._stopped:
            return
        self._stopped = True
        if self._thread is not None:
            self._httpd.shutdown()
            self._thread.join(timeout=10)
        self._httpd.server_close()


def make_server(session: Session, *, port: int = 0, token: str | None = None) -> AppServer:
    """Bind 127.0.0.1:``port`` (0 = any free port) for ``session``; call ``start()`` to serve.

    Raises ``PortInUseError`` when a requested port is taken.
    """
    token = token if token is not None else secrets.token_urlsafe(24)
    try:
        httpd = _Httpd(port, session, token)
    except OSError as e:
        # EADDRINUSE on Linux / macOS, WSAEADDRINUSE / WSAEACCES on Windows.
        if port and e.errno in (98, 48, 10048, 10013):
            raise PortInUseError(port) from e
        raise
    return AppServer(httpd, token)
