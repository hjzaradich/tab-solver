r"""Entry point of the frozen app (``TabSolver.exe``): starts ``tabapp.__main__.main``.

``freeze_support`` is needed in a frozen Windows build in case any library starts a
child process. Each running copy picks its own free port, so starting a second
instance needs nothing special.

A double-clicked windowed exe has no console, so anything that stops it must reach
``%APPDATA%\TabSolver\logs\app.log``. If even that cannot be written, a short
``TabSolver-crash.txt`` is left next to the executable.
"""

import logging
import multiprocessing
import sys
import traceback
from pathlib import Path

CRASH_FILE = "TabSolver-crash.txt"


def _exe_dir() -> Path:
    """Folder holding the running executable (or this script when run unfrozen)."""
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def run(crash_dir: Path | None = None) -> int:
    """Run the app; an unexpected crash is logged (or, failing that, written to a file) and returns 1.

    ``crash_dir`` is where the last-resort crash file goes (default: next to the exe).
    """
    try:
        # Inside the try: a broken bundle fails on this very import.
        from tabapp.__main__ import main

        return main()
    except Exception:
        detail = traceback.format_exc()
        try:
            from tabapp.applog import setup_logging

            setup_logging()
            logging.getLogger("tabapp").error("Tab Solver could not start\n%s", detail)
        except Exception:
            try:
                (crash_dir or _exe_dir()).joinpath(CRASH_FILE).write_text(detail, encoding="utf-8")
            except Exception:
                pass  # nothing left to try
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(run())
