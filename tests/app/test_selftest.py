import json

from tabapp.__main__ import main
from tabapp.session import Session


def test_selftest_writes_report_and_returns_zero(tmp_path):
    out = tmp_path / "selftest.json"
    assert main(["--selftest", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["version"] == "0.1.0"
    assert report["notes"] == report["placed"] == 15
    assert report["page_bytes"] > 500
    assert report["frozen"] is False
    assert report["webview"] is False  # the test fixture hides pywebview
    assert isinstance(report["flags"], int)


def test_selftest_accepts_a_file_argument(tmp_path):
    out = tmp_path / "selftest.json"
    assert main([str(tmp_path / "missing.musicxml"), "--selftest", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["ok"] is True


def test_selftest_reports_failure(tmp_path, monkeypatch):
    def boom(self):
        raise RuntimeError("no sample")

    monkeypatch.setattr(Session, "open_sample", boom)
    out = tmp_path / "selftest.json"
    assert main(["--selftest", str(out)]) == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert "no sample" in report["error"]


def test_selftest_ignores_system_proxy(tmp_path, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")  # nothing listens there
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    out = tmp_path / "selftest.json"
    assert main(["--selftest", str(out)]) == 0


def test_selftest_survives_unwritable_out(tmp_path):
    assert main(["--selftest", str(tmp_path / "no" / "such" / "out.json")]) == 1


def test_window_selftest_survives_unwritable_out(tmp_path):
    # pywebview is hidden by the fixture, so this is the "not installed" result path.
    assert main(["--window-selftest", str(tmp_path / "no" / "out.json")]) == 1
