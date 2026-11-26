import importlib.util
import sys
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).parents[2] / "packaging" / "launcher.py"


@pytest.fixture
def launcher():
    spec = importlib.util.spec_from_file_location("tabsolver_launcher", LAUNCHER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _break_main(monkeypatch):
    class Boom:
        def __getattr__(self, name):
            raise ImportError("simulated broken bundle")

    monkeypatch.setitem(sys.modules, "tabapp.__main__", Boom())


def _close_log_handlers():
    import logging

    logger = logging.getLogger("tabapp")
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()


def test_startup_import_error_lands_in_app_log(launcher, monkeypatch, tmp_path):
    _break_main(monkeypatch)
    try:
        assert launcher.run(crash_dir=tmp_path / "exe") == 1
        log = (tmp_path / "home" / "logs" / "app.log").read_text(encoding="utf-8")
    finally:
        _close_log_handlers()
    assert "could not start" in log and "simulated broken bundle" in log
    assert not (tmp_path / "exe" / "TabSolver-crash.txt").exists()


def test_crash_file_when_log_cannot_be_set_up(launcher, monkeypatch, tmp_path):
    _break_main(monkeypatch)

    def no_log(*a, **k):
        raise PermissionError("read-only")

    monkeypatch.setattr("tabapp.applog.setup_logging", no_log)
    exe_dir = tmp_path / "exe"
    exe_dir.mkdir()
    assert launcher.run(crash_dir=exe_dir) == 1
    text = (exe_dir / "TabSolver-crash.txt").read_text(encoding="utf-8")
    assert "simulated broken bundle" in text


def test_gives_up_silently_when_nothing_is_writable(launcher, monkeypatch, tmp_path):
    _break_main(monkeypatch)
    monkeypatch.setattr("tabapp.applog.setup_logging", lambda *a, **k: 1 / 0)
    assert launcher.run(crash_dir=tmp_path / "missing") == 1
