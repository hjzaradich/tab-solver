import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from tabapp.applog import setup_logging
from tabapp.resources import sample_path, web_dir

REPO = Path(__file__).resolve().parents[2]


def test_sample_matches_fixture():
    fixture = REPO / "tests" / "fixtures" / "study.musicxml"
    assert sample_path().read_bytes() == fixture.read_bytes()


def test_web_dir_is_inside_package():
    assert web_dir().parent.name == "tabapp"
    assert (web_dir() / "index.html").is_file()


def test_setup_logging_writes_to_data_dir(tmp_path):
    logger = logging.getLogger("tabapp")
    try:
        p = setup_logging()
        setup_logging()
        logger.error("boom")
        for h in logger.handlers:
            h.flush()
        assert p == tmp_path / "home" / "logs" / "app.log"
        assert "boom" in p.read_text(encoding="utf-8")
        assert sum(isinstance(h, RotatingFileHandler) for h in logger.handlers) == 1
        assert logger.propagate and logger.level == logging.INFO
    finally:
        # Close handlers so Windows can delete tmp_path.
        for h in list(logger.handlers):
            logger.removeHandler(h)
            h.close()
