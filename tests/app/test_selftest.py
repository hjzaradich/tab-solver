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
