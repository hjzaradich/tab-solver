"""Entry point of the frozen app (``TabSolver.exe``): starts ``tabapp.__main__.main``.

``freeze_support`` is needed in a frozen Windows build in case any library starts a
child process. Each running copy picks its own free port, so starting a second
instance needs nothing special.

A double-clicked windowed exe has no console, so anything that stops it before the
app's own logging could report must still reach ``%APPDATA%\TabSolver\logs\app.log``.
"""

import logging
import multiprocessing
import sys


def run() -> int:
    """Run the app; an unexpected crash is written to the log file and returns 1."""
    from tabapp.__main__ import main

    try:
        return main()
    except Exception:
        # start_app has normally set the log file up already; this covers a failure before that.
        from tabapp.applog import setup_logging

        setup_logging()
        logging.getLogger("tabapp").exception("Tab Solver could not start")
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(run())
