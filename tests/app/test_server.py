import http.client
import json
import logging
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tabapp import server as server_mod
from tabapp.server import ROUTES, PortInUseError, make_server
from tabapp.session import Session

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
_DEFAULT = object()


@pytest.fixture
def sess():
    s = Session()
    yield s
    s.close()


@pytest.fixture
def srv(sess):
    server = make_server(sess)
    server.start()
    yield server
    server.stop()


class Reply:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def json(self):
        return json.loads(self.body.decode("utf-8"))


def raw(srv, method, path, body=None, token=_DEFAULT, headers=None):
    """One request; an HTTP error status is returned, not raised."""
    h = dict(headers or {})
    token = srv.token if token is _DEFAULT else token
    if token is not None:
        h["X-App-Token"] = token
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(srv.url.rstrip("/") + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return Reply(r.status, r.headers, r.read())
    except urllib.error.HTTPError as e:
        with e:
            return Reply(e.code, e.headers, e.read())


def call(srv, method, path, body=None, **kw):
    """A request that must succeed; returns the JSON reply."""
    r = raw(srv, method, path, body, **kw)
    assert r.status == 200, r.body
    return r.json


def open_sample(srv):
    return call(srv, "POST", "/api/open-sample")


# --- static files ---

def test_index_carries_token(srv):
    r = raw(srv, "GET", "/", token=None)
    assert r.status == 200
    body = r.body.decode("utf-8")
    assert srv.token in body and "{{TOKEN}}" not in body
    assert f'<meta name="app-token" content="{srv.token}">' in body


def test_html_headers(srv):
    r = raw(srv, "GET", "/", token=None)
    assert r.headers["Content-Type"] == "text/html; charset=utf-8"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Content-Security-Policy"] == (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        "frame-src 'self'; object-src 'none'; base-uri 'none'")


def test_static_files_and_traversal(srv):
    assert raw(srv, "GET", "/index.html", token=None).status == 200
    assert raw(srv, "GET", "/style.css", token=None).status in (200, 404)
    for bad in ("/../settings.py", "/%2e%2e/session.py", "/api.py", "/..%5csession.py",
                "/nothing.js", "/.hidden.html"):
        assert raw(srv, "GET", bad, token=None).status == 404, bad


@pytest.mark.parametrize("name, ctype", [
    ("a.css", "text/css; charset=utf-8"), ("a.js", "text/javascript; charset=utf-8"),
    ("a.svg", "image/svg+xml"), ("a.png", "image/png"), ("a.ico", "image/x-icon"),
])
def test_static_content_types(srv, monkeypatch, tmp_path, name, ctype):
    (tmp_path / name).write_bytes(b"x")
    (tmp_path / "secret.py").write_bytes(b"x")
    monkeypatch.setattr(server_mod, "web_dir", lambda: tmp_path)
    r = raw(srv, "GET", "/" + name, token=None)
    assert r.status == 200 and r.body == b"x"
    assert r.headers["Content-Type"] == ctype
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "Content-Security-Policy" not in r.headers
    assert raw(srv, "GET", "/secret.py", token=None).status == 404


def test_static_wrong_method_is_405(srv):
    assert raw(srv, "POST", "/index.html", b"", token=None).status == 405
    assert raw(srv, "POST", "/nothing.txt", b"", token=None).status == 404


# --- access control ---

def test_api_needs_token(srv):
    r = raw(srv, "GET", "/api/state", token=None)
    assert (r.status, r.json) == (403, {"error": "Forbidden"})
    r = raw(srv, "GET", "/api/state", token="wrong")
    assert (r.status, r.json) == (403, {"error": "Forbidden"})
    assert raw(srv, "GET", "/api/state", token="wröng").status == 403
    assert raw(srv, "GET", "/api/state").status == 200
    # Forbidden comes before not-found and before the method check.
    assert raw(srv, "GET", "/api/nope", token=None).status == 403
    assert raw(srv, "GET", "/api/pin", token=None).status == 403


def test_api_rejects_foreign_host(srv):
    r = raw(srv, "GET", "/api/state", headers={"Host": "evil.example"})
    assert (r.status, r.json) == (403, {"error": "Forbidden"})
    r = raw(srv, "GET", "/api/state", headers={"Host": f"evil.example:{srv.port}"})
    assert r.status == 403


def test_api_accepts_both_local_hosts_in_any_case(srv):
    for host in (f"127.0.0.1:{srv.port}", f"localhost:{srv.port}", f"LocalHost:{srv.port}"):
        assert raw(srv, "GET", "/api/state", headers={"Host": host}).status == 200, host
    assert raw(srv, "GET", "/api/state", headers={"Host": "localhost:1"}).status == 403


def test_query_token_only_works_on_downloads(srv):
    assert raw(srv, "GET", f"/api/state?token={srv.token}", token=None).status == 403
    assert raw(srv, "GET", f"/api/scan?token={srv.token}", token=None).status == 403
    assert raw(srv, "GET", f"/api/original?token={srv.token}", token=None).status == 404


def test_replies_are_no_store_and_nosniff(srv):
    for r in (raw(srv, "GET", "/api/state"), raw(srv, "GET", "/api/nope"),
              raw(srv, "GET", "/api/state", token=None)):
        assert r.headers["Cache-Control"] == "no-store"
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["Content-Type"] == "application/json; charset=utf-8"


# --- commands ---

def test_state_open_pin_flow(srv):
    v = open_sample(srv)
    assert v["document"]["name"] == "Sample study.musicxml"
    assert call(srv, "GET", "/api/state")["document"]["name"] == "Sample study.musicxml"
    v = call(srv, "POST", "/api/pin", {"note_id": 0, "string": 2, "fret": 5})
    assert v["pins"] == {"0": [2, 5]}
    v = call(srv, "POST", "/api/unpin", {"note_id": 0})
    assert v["pins"] == {}
    v = call(srv, "POST", "/api/instrument", {"capo": 2})
    assert v["instrument"]["capo"] == 2
    v = call(srv, "POST", "/api/clear-pins")
    assert v["pins"] == {}


def test_clear_pins_removes_a_pin(srv):
    open_sample(srv)
    call(srv, "POST", "/api/pin", {"note_id": 0, "string": 2, "fret": 5})
    assert call(srv, "POST", "/api/clear-pins")["pins"] == {}


def test_display_route(srv):
    assert call(srv, "GET", "/api/state")["display"] == {"show_notation": False}
    assert call(srv, "POST", "/api/display", {"show_notation": True})["display"] == {"show_notation": True}
    r = raw(srv, "POST", "/api/display", {"show_notation": "on"})
    assert (r.status, r.json) == (400, {"error": "That display setting is not valid."})
    assert raw(srv, "POST", "/api/display", b"[1]").status == 400
    assert raw(srv, "GET", "/api/display").status == 405
    assert call(srv, "GET", "/api/state")["display"] == {"show_notation": True}


def test_edit_undo_redo_routes(srv):
    r = raw(srv, "POST", "/api/edit", {"op": "key", "fifths": 1})
    assert (r.status, r.json) == (400, {"error": "Open a piece first."})
    open_sample(srv)
    v = call(srv, "POST", "/api/edit", {"op": "move", "note_id": 0, "steps": 1})
    assert v["edits"] == {"count": 1, "can_undo": True, "can_redo": False, "locked": False, "locked_reason": None} and v["focus_note"] == 0
    v = call(srv, "POST", "/api/undo")
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": True, "locked": False, "locked_reason": None}
    v = call(srv, "POST", "/api/redo", {})
    assert v["edits"]["count"] == 1
    assert call(srv, "POST", "/api/undo", b"")["edits"]["count"] == 0
    for path in ("/api/edit", "/api/undo", "/api/redo"):
        assert raw(srv, "GET", path).status == 405
        assert raw(srv, "POST", path, token=None).status == 403


@pytest.mark.parametrize("body, error", [
    (b"{", "Bad request."), (b"[1]", "Bad request."), (b"", "Bad request."), (b'"key"', "Bad request."),
    ({}, "That correction is not valid."), ({"op": "key", "fifths": 9}, "That correction is not valid."),
    ({"op": "delete", "note_id": 99}, "That note is not in this piece."),
    ({"op": "add", "note_id": 12, "direction": "above"}, "A note cannot be added to a grace note."),
])
def test_bad_edit_bodies_are_400(srv, body, error):
    open_sample(srv)
    r = raw(srv, "POST", "/api/edit", body)
    assert (r.status, r.json) == (400, {"error": error})
    assert call(srv, "GET", "/api/state")["edits"]["count"] == 0


@pytest.mark.parametrize("path, body", [
    ("/api/edit", {"op": "move", "note_id": 0, "steps": 1}), ("/api/undo", {}), ("/api/redo", {}),
    ("/api/pin", {"note_id": 0, "string": 2, "fret": 5}), ("/api/unpin", {"note_id": 0}),
    ("/api/clear-pins", {}), ("/api/external/load", {}),
])
def test_commands_for_a_stale_revision_are_refused(srv, path, body):
    revision = open_sample(srv)["document"]["revision"]
    r = raw(srv, "POST", path, {**body, "revision": revision + 1})
    # 409, so the page knows to fetch the state again (the session's StaleError).
    assert (r.status, r.json) == (409, {"error": "The piece changed. Try again."})
    assert call(srv, "GET", "/api/state")["document"]["revision"] == revision


def test_commands_for_the_current_revision_go_through(srv):
    v = open_sample(srv)
    v = call(srv, "POST", "/api/edit", {"op": "move", "note_id": 0, "steps": 1, "revision": v["document"]["revision"]})
    v = call(srv, "POST", "/api/pin", {"note_id": 1, "string": 2, "fret": 8, "revision": v["document"]["revision"]})
    assert v["pins"] == {"1": [2, 8]}
    v = call(srv, "POST", "/api/undo", {"revision": v["document"]["revision"]})
    assert v["edits"]["count"] == 0
    assert raw(srv, "POST", "/api/undo", b"[1]").status == 400


def test_scan_route(srv):
    assert call(srv, "GET", "/api/scan") == {"state": "idle", "message": "", "file": ""}


def test_upload_with_unicode_name(srv):
    v = call(srv, "POST", "/api/open?name=Canci%C3%B3n%20(1).musicxml", STUDY.read_bytes())
    assert v["document"]["name"] == "Canción (1).musicxml"


def test_upload_name_is_reduced_to_base_name(srv):
    for name in ("..%2F..%2Fx%2Fa.musicxml", "C%3A%5Cdir%5Ca.musicxml", "dir/sub%5Ca.musicxml"):
        v = call(srv, "POST", f"/api/open?name={name}", STUDY.read_bytes())
        assert v["document"]["name"] == "a.musicxml", name
    assert raw(srv, "POST", "/api/open?name=dir%2F", b"x").status == 400


def test_upload_reads_exactly_content_length(srv, sess):
    data = STUDY.read_bytes()
    v = call(srv, "POST", "/api/open?name=s.musicxml", data)
    assert v["document"]["name"] == "s.musicxml"
    assert sess.export("project")[1]  # the whole file arrived, so it round-trips


def test_bad_upload_returns_400(srv):
    r = raw(srv, "POST", "/api/open?name=x.musicxml", b"hello")
    assert r.status == 400 and r.json["error"].startswith("Cannot open x.musicxml")
    assert raw(srv, "POST", "/api/open", b"hello").status == 400
    assert raw(srv, "POST", "/api/open?name=", b"hello").status == 400


def test_bad_content_length_is_400(srv):
    for value in ("abc", "-5", "1.5"):
        conn = http.client.HTTPConnection("127.0.0.1", srv.port)
        try:
            conn.putrequest("POST", "/api/open?name=a.musicxml")
            conn.putheader("X-App-Token", srv.token)
            conn.putheader("Content-Length", value)
            conn.endheaders()
            assert conn.getresponse().status == 400, value
        finally:
            conn.close()


def test_chunked_upload_is_400(srv):
    crlf = chr(13) + chr(10)
    request = crlf.join([
        "POST /api/open?name=a.musicxml HTTP/1.1", f"Host: 127.0.0.1:{srv.port}",
        f"X-App-Token: {srv.token}", "Transfer-Encoding: chunked", "", ""])
    with socket.create_connection(("127.0.0.1", srv.port), timeout=5) as s:
        s.sendall(request.encode())
        assert s.recv(64).startswith(b"HTTP/1.0 400")
    assert call(srv, "GET", "/api/scan")["state"] == "idle"


def test_session_error_is_400(srv):
    r = raw(srv, "POST", "/api/pin", {"note_id": 0, "string": 1, "fret": 0})
    assert (r.status, r.json) == (400, {"error": "Open a piece first."})


def test_session_error_is_logged_once_with_one_traceback(srv, caplog):
    # Item L: the session logs a wrapped error with its traceback; the server adds one
    # INFO line without a second traceback.
    with caplog.at_level(logging.DEBUG, logger="tabapp"):
        raw(srv, "POST", "/api/pin", {"note_id": 0, "string": 1, "fret": 0})
        r = raw(srv, "POST", "/api/open?name=bad.musicxml", b"nope")
    assert r.status == 400
    failed = [rec for rec in caplog.records if rec.getMessage().startswith("request failed")]
    assert [rec.getMessage() for rec in failed] == [
        "request failed: Open a piece first.", f"request failed: {r.json['error']}"]
    assert all(rec.levelno == logging.INFO and not rec.exc_info for rec in failed)
    assert sum(bool(rec.exc_info) for rec in caplog.records) == 1  # the session's own


def test_bad_json_is_400(srv):
    open_sample(srv)
    bad = [b"{", b"", b"[1]", b'"x"', b"\xff\xfe",
           json.dumps({"note_id": 0, "string": 1}).encode(),      # missing key
           json.dumps({"note_id": "0", "string": 1, "fret": 0}).encode(),
           json.dumps({"note_id": 0.5, "string": 1, "fret": 0}).encode()]
    for body in bad:
        r = raw(srv, "POST", "/api/pin", body)
        assert r.status == 400, body
        assert "error" in r.json
    assert raw(srv, "POST", "/api/pin", b"{").json == {"error": "Bad request."}
    assert raw(srv, "POST", "/api/unpin", {}).json == {"error": "Bad request."}
    assert raw(srv, "POST", "/api/instrument", b"[]").json == {"error": "Bad request."}


def test_scanner_route_is_gone(srv, tmp_path):
    # File-system paths never arrive over HTTP; only the native bridge sets the scanner.
    assert raw(srv, "POST", "/api/scanner", {"path": str(tmp_path)}).status == 404
    assert raw(srv, "POST", "/api/scanner", {"path": "x"}, token=None).status == 403
    assert ("POST", "/api/scanner") not in ROUTES


def test_no_route_handler_takes_a_path_from_the_body():
    import inspect
    for name in set(ROUTES.values()):
        src = inspect.getsource(getattr(server_mod._Handler, name))
        assert "set_audiveris_path" not in src and "set_musescore_path" not in src, name
        assert "set_homr_path" not in src and "set_scanner_path" not in src, name
        assert '"path"' not in src, name


def test_export_download(srv):
    open_sample(srv)
    r = raw(srv, "GET", f"/api/export?format=text&token={srv.token}", token=None)
    assert r.status == 200
    assert "attachment" in r.headers["Content-Disposition"]
    assert "filename*=UTF-8''Sample%20study.tab.txt" in r.headers["Content-Disposition"]
    assert r.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.body.decode("utf-8").startswith("Sample study.musicxml")
    assert raw(srv, "GET", "/api/export?format=text", token=None).status == 403
    assert raw(srv, "GET", f"/api/export?format=text&token=bad", token=None).status == 403
    assert raw(srv, "GET", f"/api/export?format=pdf&token={srv.token}", token=None).status == 400
    assert raw(srv, "GET", f"/api/export?token={srv.token}", token=None).status == 400


def test_export_other_formats_and_header_token(srv):
    open_sample(srv)
    xml = raw(srv, "GET", "/api/export?format=musicxml")
    assert xml.status == 200
    assert xml.headers["Content-Type"] == "application/vnd.recordare.musicxml+xml"
    proj = raw(srv, "GET", "/api/export?format=project")
    assert proj.status == 200 and proj.headers["Content-Type"] == "application/octet-stream"


def test_export_with_unicode_name_is_percent_encoded(srv):
    call(srv, "POST", "/api/open?name=Canci%C3%B3n.musicxml", STUDY.read_bytes())
    r = raw(srv, "GET", "/api/export?format=text")
    assert "filename*=UTF-8''Canci%C3%B3n.tab.txt" in r.headers["Content-Disposition"]


def test_export_without_document_is_400(srv):
    assert raw(srv, "GET", "/api/export?format=text").json == {"error": "Open a piece first."}


def test_original_404_without_scan(srv):
    assert raw(srv, "GET", f"/api/original?token={srv.token}", token=None).status == 404
    open_sample(srv)
    assert raw(srv, "GET", f"/api/original?token={srv.token}", token=None).status == 404
    assert raw(srv, "GET", "/api/original", token=None).status == 403


@pytest.mark.parametrize("suffix, ctype", [
    (".pdf", "application/pdf"), (".png", "image/png"), (".jpg", "image/jpeg"),
    (".jpeg", "image/jpeg"), (".tif", "image/tiff"), (".tiff", "image/tiff"),
    (".bmp", "image/bmp"), (".xyz", "application/octet-stream"),
])
def test_original_served_inline_with_content_type(srv, sess, monkeypatch, tmp_path, suffix, ctype):
    f = tmp_path / f"page{suffix}"
    f.write_bytes(b"PAGE")
    monkeypatch.setattr(sess, "original_path", lambda: f)
    r = raw(srv, "GET", f"/api/original?token={srv.token}", token=None)
    assert r.status == 200 and r.body == b"PAGE"
    assert r.headers["Content-Type"] == ctype
    assert r.headers["Content-Disposition"] == "inline"
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_original_missing_file_is_404(srv, sess, monkeypatch, tmp_path):
    monkeypatch.setattr(sess, "original_path", lambda: tmp_path / "gone.pdf")
    assert raw(srv, "GET", f"/api/original?token={srv.token}", token=None).status == 404


# --- errors ---

def test_unknown_route_and_method(srv):
    r = raw(srv, "GET", "/api/nope")
    assert (r.status, r.json) == (404, {"error": "Not found."})
    assert raw(srv, "GET", "/api/pin").status == 405
    assert raw(srv, "POST", "/api/state", b"").status == 405
    assert raw(srv, "DELETE", "/api/state").status == 405
    assert raw(srv, "POST", "/api/export", b"").status == 405


def test_too_large(srv):
    r = raw(srv, "POST", "/api/open?name=a.musicxml", b"tiny",
            headers={"Content-Length": "200000000"})
    assert (r.status, r.json) == (413, {"error": "That file is too large."})
    assert call(srv, "GET", "/api/scan")["state"] == "idle"  # server still fine


def test_unexpected_error_is_500_and_logged(srv, sess, monkeypatch, caplog):
    def boom():
        raise RuntimeError("kaboom")
    monkeypatch.setattr(sess, "view", boom)
    with caplog.at_level(logging.ERROR, logger="tabapp"):
        r = raw(srv, "GET", "/api/state")
    assert (r.status, r.json) == (500, {"error": "Something went wrong. Details are in the log."})
    assert "kaboom" in caplog.text
    assert "kaboom" not in r.body.decode("utf-8")


def test_request_log_goes_to_logger_not_stderr(srv, caplog, capsys):
    with caplog.at_level(logging.DEBUG, logger="tabapp"):
        raw(srv, "GET", "/api/scan")
    assert "GET /api/scan" in caplog.text
    assert capsys.readouterr().err == ""


# --- lifecycle and table ---

def test_server_binds_loopback_and_reports_url(srv):
    assert srv.url == f"http://127.0.0.1:{srv.port}/"
    assert srv.port > 0 and srv.token
    assert srv._httpd.server_address[0] == "127.0.0.1"


def test_default_tokens_differ_and_explicit_token_is_used(sess):
    a, b = make_server(sess), make_server(sess, token="fixed")
    try:
        assert a.token != b.token and len(a.token) >= 32
        assert b.token == "fixed"
    finally:
        a.stop()
        b.stop()


def test_stop_twice_and_without_start(sess):
    s = make_server(sess)
    s.start()
    s.stop()
    s.stop()
    never = make_server(sess)
    never.stop()
    never.stop()
    with pytest.raises(OSError):
        urllib.request.urlopen(s.url, timeout=2)


def test_busy_port_raises(sess, srv):
    with pytest.raises(PortInUseError) as e:
        make_server(sess, port=srv.port)
    assert e.value.port == srv.port


def test_routes_table_points_at_handler_methods():
    assert len(ROUTES) == 19
    for (method, path), name in ROUTES.items():
        assert method in ("GET", "POST") and path.startswith("/api/")
        assert callable(getattr(server_mod._Handler, name)), name


# --- fix round 1 ---

@pytest.mark.parametrize("path", ["/C:foo.css", "/a:b.png", "/index.html::$DATA", "/C%3Afoo.css"])
def test_static_rejects_colon_names(srv, path):
    assert raw(srv, "GET", path, token=None).status == 404


def test_static_file_must_resolve_inside_web_dir(srv, monkeypatch, tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "a.css").write_bytes(b"x")
    (tmp_path / "other.css").write_bytes(b"secret")
    try:
        (tmp_path / "web" / "link.css").symlink_to(tmp_path / "other.css")
    except OSError:
        pytest.skip("no symlinks")
    monkeypatch.setattr(server_mod, "web_dir", lambda: tmp_path / "web")
    assert raw(srv, "GET", "/a.css", token=None).status == 200
    assert raw(srv, "GET", "/link.css", token=None).status == 404


def _stalled(srv, head_extra, send_body=b""):
    s = socket.create_connection(("127.0.0.1", srv.port), timeout=10)
    crlf = chr(13) + chr(10)
    head = crlf.join(["POST /api/open?name=a.musicxml HTTP/1.1", f"Host: 127.0.0.1:{srv.port}",
                      f"X-App-Token: {srv.token}", *head_extra, "", ""])
    s.sendall(head.encode() + send_body)
    return s


def test_stalled_client_times_out_and_does_not_block_others(srv, monkeypatch):
    monkeypatch.setattr(server_mod._Handler, "timeout", 0.5)
    before = threading.active_count()
    s = _stalled(srv, ["Content-Length: 1000000"], b"abc")
    try:
        assert call(srv, "GET", "/api/scan")["state"] == "idle"
        s.settimeout(5)
        for _ in range(50):  # the stalled handler thread ends once its timeout passes
            if threading.active_count() <= before:
                break
            time.sleep(0.1)
        assert threading.active_count() <= before
    finally:
        s.close()


def test_default_timeout_is_set():
    assert 0 < server_mod._Handler.timeout <= 60


def test_short_body_is_400_and_opens_nothing(srv, sess):
    s = _stalled(srv, ["Content-Length: 5000"], b"<score-partwise>")
    with s:
        s.shutdown(socket.SHUT_WR)
        assert s.recv(64).startswith(b"HTTP/1.0 400")
    assert sess.view()["document"] is None


def test_tokens_never_reach_the_log(srv, sess, monkeypatch, caplog):
    open_sample(srv)
    with caplog.at_level(logging.DEBUG, logger="tabapp"):
        assert raw(srv, "GET", f"/api/export?format=text&token={srv.token}", token=None).status == 200
        monkeypatch.setattr(sess, "export", lambda fmt: (_ for _ in ()).throw(RuntimeError("boom")))
        assert raw(srv, "GET", f"/api/export?format=text&token={srv.token}", token=None).status == 500
    assert "boom" in caplog.text
    assert srv.token not in caplog.text
    assert "/api/export" in caplog.text


def test_json_body_over_1mb_is_400(srv):
    r = raw(srv, "POST", "/api/instrument", b"{}", headers={"Content-Length": str(1024 * 1024 + 1)})
    assert (r.status, r.json) == (400, {"error": "Bad request."})


def test_deeply_nested_json_is_400(srv):
    r = raw(srv, "POST", "/api/instrument", b"[" * 100000)
    assert (r.status, r.json) == (400, {"error": "Bad request."})


def test_html_needs_local_host(srv, monkeypatch, tmp_path):
    for path in ("/", "/index.html"):
        assert raw(srv, "GET", path, token=None, headers={"Host": "evil.example"}).status == 403
        assert raw(srv, "GET", path, token=None, headers={"Host": f"localhost:{srv.port}"}).status == 200
    (tmp_path / "a.css").write_bytes(b"x")
    monkeypatch.setattr(server_mod, "web_dir", lambda: tmp_path)
    assert raw(srv, "GET", "/a.css", token=None, headers={"Host": "evil.example"}).status == 200


# --- final fix wave ---

def test_stop_is_quick(sess):
    """N: serve_forever polls every POLL_INTERVAL seconds, so stop() returns at once."""
    assert server_mod.AppServer.POLL_INTERVAL <= 0.05
    s = make_server(sess)
    s.start()
    t0 = time.perf_counter()
    s.stop()
    assert time.perf_counter() - t0 < 0.3


@pytest.mark.parametrize("path", ["/index%2Ehtml", "/INDEX.HTML", "/index%2ehtml", "/%69ndex.html"])
def test_html_host_check_uses_the_decoded_name(srv, path):
    # Item I: any spelling that serves the page (and its token) needs a local Host.
    assert raw(srv, "GET", path, token=None, headers={"Host": "evil.example"}).status == 403
    r = raw(srv, "GET", path, token=None, headers={"Host": f"127.0.0.1:{srv.port}"})
    if r.status == 200:  # a case-sensitive file system may not find INDEX.HTML at all
        assert srv.token in r.body.decode("utf-8")
    else:
        assert r.status == 404


# --- Edit in MuseScore (a fake MuseScore; see fake_musescore.py) ---

FAKE_MUSESCORE = [sys.executable, str(Path(__file__).with_name("fake_musescore.py"))]


@pytest.fixture
def musescore_srv():
    """A server whose session runs the fake MuseScore (conftest kills every fake window afterwards)."""
    from tabapp.settings import Settings

    s = Session(settings=Settings(musescore_path=sys.executable),
                musescore_convert_command=lambda exe, src, dst: [*FAKE_MUSESCORE, "-o", str(dst), str(src)],
                musescore_open_command=lambda exe, f: [*FAKE_MUSESCORE, str(f)])
    server = make_server(s)
    server.start()
    yield server, s
    server.stop()
    s.close()


def test_external_routes(musescore_srv, tmp_path):
    import os
    import zipfile

    from tabsolver.musicxml_edit import delete_note

    srv, s = musescore_srv
    idle = {"state": "idle", "changed": False, "message": "", "done_label": "Done"}
    assert call(srv, "GET", "/api/external") == idle
    assert raw(srv, "POST", "/api/external/start").json == {"error": "Open a piece first."}
    open_sample(srv)
    v = call(srv, "POST", "/api/external/start")
    assert v["external"]["state"] == "open" and v["external"]["program"] == "MuseScore"
    assert call(srv, "GET", "/api/external")["changed"] is False
    r = raw(srv, "POST", "/api/external/load")
    assert r.status == 400 and r.json["error"].startswith("No saved changes were found.")

    edited = tmp_path / "edited.musicxml"
    delete_note(STUDY, edited, note_id=2)
    mscz = s._external.mscz
    t = mscz.stat().st_mtime_ns + 2_000_000_000
    with zipfile.ZipFile(mscz, "w") as z:
        z.writestr("score.musicxml", edited.read_bytes())
    os.utime(mscz, ns=(t, t))
    assert call(srv, "GET", "/api/external")["changed"] is True

    v = call(srv, "POST", "/api/external/load")
    assert v["score"]["stats"]["notes"] == 14 and v["notices"] == ["Loaded your changes from MuseScore."]
    assert v["edits"]["can_undo"] is True
    v = call(srv, "POST", "/api/external/end")
    assert v["external"]["state"] == "idle"
    assert call(srv, "GET", "/api/external") == idle
    assert raw(srv, "POST", "/api/external/load").json == {"error": "Nothing is being edited in MuseScore."}
    assert raw(srv, "GET", "/api/external/start").status == 405
    assert raw(srv, "GET", "/api/external", token=None).status == 403


def test_no_corrections_over_http_while_open(musescore_srv):
    srv, s = musescore_srv
    locked = "The piece is open in MuseScore. Load your changes or click Done before correcting it here."
    open_sample(srv)
    v = call(srv, "POST", "/api/external/start")
    assert v["edits"]["locked"] is True and v["edits"]["locked_reason"] == locked
    rev = v["document"]["revision"]
    for path, body in (("/api/edit", {"op": "key", "fifths": 1, "revision": rev}),
                       ("/api/undo", {"revision": rev}), ("/api/redo", {"revision": rev})):
        r = raw(srv, "POST", path, body)
        assert (r.status, r.json) == (400, {"error": locked}), path
    assert call(srv, "POST", "/api/pin", {"note_id": 0, "string": 2, "fret": 5})["pins"] == {"0": [2, 5]}
    v = call(srv, "POST", "/api/external/end")
    assert v["edits"]["locked"] is False
    rev = v["document"]["revision"]
    assert call(srv, "POST", "/api/edit", {"op": "key", "fifths": 1, "revision": rev})["edits"]["count"] == 1


# --- which program reads pages ---

def test_scan_engine_route(sess, srv):
    v = call(srv, "POST", "/api/scan-engine", {"engine": "audiveris"})
    assert v["scanner"]["engine"] == "audiveris" and sess.view()["scanner"]["engine"] == "audiveris"
    r = raw(srv, "POST", "/api/scan-engine", {"engine": "both"})
    assert (r.status, r.json) == (400, {"error": "That scanner setting is not valid."})
    assert raw(srv, "POST", "/api/scan-engine", {"engine": ["homr"]}).status == 400
    assert raw(srv, "POST", "/api/scan-engine", {"path": "C:/x/homr.exe"}).status == 400
    assert raw(srv, "POST", "/api/scan-engine", b"[1]").status == 400
    assert raw(srv, "GET", "/api/scan-engine").status == 405
    assert raw(srv, "POST", "/api/scan-engine", {"engine": "homr"}, token=None).status == 403
    assert sess.view()["scanner"]["engine"] == "audiveris"
