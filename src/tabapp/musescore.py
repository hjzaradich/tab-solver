"""Running the external notation editor MuseScore Studio for the "Edit in MuseScore" hand-off.

This module knows how to find MuseScore, build its two command lines (a headless
conversion, ``MuseScore4.exe -o <dst> <src>``, whose output format follows ``dst``'s
extension; and opening its window on a file), run a conversion with a time limit, and
start the window detached so it blocks nothing (``launch`` keeps the process objects of
the windows it started in ``_LAUNCHED`` and hands out only their ids). It knows nothing
about the session; ``session.py`` orchestrates the hand-off.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Sequence

from tabapp.scan import kill_tree, which_program

log = logging.getLogger("tabapp")

MUSESCORE_URL = "https://musescore.org/download"

# Without this flag Windows opens a console window for the converter.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
# WHY detached: the window must not share the app's console, must not be stopped by a
# Ctrl+C aimed at the app, and keeps running after the app exits (the player may be
# working in it). The app never waits for it.
_DETACHED = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0
_OUTPUT_LINES = 8  # converter output lines kept in the log on failure

_CANNOT_CONVERT = "MuseScore could not convert the piece."

# The windows launch() started that may still run. WHY: dropping a Popen whose process
# still runs makes Python warn (ResourceWarning) and the app never waits for a window, so
# the objects are kept here for the life of the app, and forgotten once they have ended.
_LAUNCHED: list[subprocess.Popen] = []


class MuseScoreError(Exception):
    """MuseScore could not do what was asked; the message is written for the player."""


def find_musescore(configured: str = "") -> Path | None:
    """The MuseScore program to run, or ``None`` when it is not on this computer.

    Returns the first existing file among: ``configured`` (when non-empty),
    ``$MUSESCORE_EXE``, ``%ProgramFiles%\\MuseScore 4\\bin\\MuseScore4.exe``,
    ``%ProgramFiles%\\MuseScore Studio 4\\bin\\MuseScore4.exe``,
    ``%ProgramFiles%\\MuseScore 3\\bin\\MuseScore3.exe``,
    ``%LOCALAPPDATA%\\Programs\\MuseScore 4\\bin\\MuseScore4.exe``, then ``MuseScore4``,
    ``MuseScore3`` or ``mscore`` on the ``PATH`` (a ``.exe`` only, see
    ``scan.which_program``). Unset variables are skipped. The file system is checked on
    every call, so the answer follows installs and uninstalls.
    """
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    if os.environ.get("MUSESCORE_EXE"):
        candidates.append(os.environ["MUSESCORE_EXE"])
    for var, rel in (("ProgramFiles", ("MuseScore 4", "bin", "MuseScore4.exe")),
                     ("ProgramFiles", ("MuseScore Studio 4", "bin", "MuseScore4.exe")),
                     ("ProgramFiles", ("MuseScore 3", "bin", "MuseScore3.exe")),
                     ("LOCALAPPDATA", ("Programs", "MuseScore 4", "bin", "MuseScore4.exe"))):
        if os.environ.get(var):
            candidates.append(str(Path(os.environ[var], *rel)))
    for candidate in candidates:
        if Path(candidate).is_file():
            return Path(candidate)
    for name in ("MuseScore4", "MuseScore3", "mscore"):
        found = which_program(name)
        if found is not None:
            return found
    return None


def convert_command(exe: Path, src: Path, dst: Path) -> list[str]:
    """The headless command that converts ``src`` to ``dst`` (format from ``dst``'s extension)."""
    return [str(exe), "-o", str(dst), str(src)]


def open_command(exe: Path, file: Path) -> list[str]:
    """The command that opens MuseScore's window on ``file``."""
    return [str(exe), str(file)]


def convert(command: Sequence[str], dst: Path, *, timeout: float = 180.0,
            on_start: Callable[[subprocess.Popen], None] | None = None) -> None:
    """Run the conversion ``command``, which must write ``dst``; returns when it has.

    Success is exit code 0 AND ``dst`` existing and not empty; a ``dst`` left from
    before is removed first, so it can never count. ``on_start`` receives the process
    as soon as it runs (so a caller can stop it with ``kill_tree``). Raises
    ``MuseScoreError``: it cannot start, it takes longer than ``timeout`` seconds (it is
    then stopped with every process it started), or anything else went wrong.
    """
    dst = Path(dst)
    try:
        dst.unlink(missing_ok=True)
    except OSError as e:
        raise MuseScoreError(_CANNOT_CONVERT) from e
    try:
        proc = subprocess.Popen(list(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace",
                                creationflags=_NO_WINDOW)
    except OSError as e:
        raise MuseScoreError(f"MuseScore could not be started: {e.strerror or e}") from e
    try:
        if on_start is not None:
            on_start(proc)
        output, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop(proc)
        raise MuseScoreError("MuseScore took too long and was stopped.") from None
    except BaseException:
        _stop(proc)  # nobody else holds the process to stop it
        raise
    ok = proc.returncode == 0 and dst.is_file() and dst.stat().st_size > 0
    if not ok:
        tail = [line for line in (output or "").splitlines() if line.strip()][-_OUTPUT_LINES:]
        log.warning("MuseScore conversion to %s failed (exit code %s): %s", dst.name, proc.returncode,
                    " | ".join(tail) or "no output")
        raise MuseScoreError(_CANNOT_CONVERT)


def _stop(proc: subprocess.Popen) -> None:
    """Kill the converter's whole tree, then close its output pipe without waiting forever."""
    kill_tree(proc)
    try:
        proc.communicate(timeout=5)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        pass  # a pipe still held by a stray process: give up on reading it


def launch(command: Sequence[str]) -> int:
    """Start MuseScore's window with ``command``, detached; return at once with its process id.

    The app never waits for it nor stops it. Raises ``MuseScoreError`` when it cannot be
    started.
    """
    _LAUNCHED[:] = [p for p in _LAUNCHED if p.poll() is None]
    try:
        proc = subprocess.Popen(list(command), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True, creationflags=_DETACHED)
    except OSError as e:
        raise MuseScoreError(f"MuseScore could not be started: {e.strerror or e}") from e
    _LAUNCHED.append(proc)
    return proc.pid
