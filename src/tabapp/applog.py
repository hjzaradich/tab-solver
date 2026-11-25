"""Logging setup: one rotating log file under the data folder."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from tabapp.settings import data_dir


def setup_logging(debug: bool = False) -> Path:
    """Attach a file handler to the "tabapp" logger and return the log path.

    Idempotent. Only a file handler is used: a windowed exe has no stderr.
    Propagation stays on so test log capture still sees records.
    """
    logs = data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / "app.log"
    logger = logging.getLogger("tabapp")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    for h in logger.handlers:
        if isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == path.resolve():
            return path
    # A handler for another data folder (tests redirect it) is replaced.
    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler):
            logger.removeHandler(h)
            h.close()
    handler = RotatingFileHandler(
        path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    logger.addHandler(handler)
    return path
