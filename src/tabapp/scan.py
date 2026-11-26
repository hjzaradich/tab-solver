"""Running the external program Audiveris to turn a scanned page into MusicXML.

This module knows how to find Audiveris, build its command line, run it with a
time limit, stop it (with every process it started), turn its log lines into
short progress text, and collect the MusicXML files it wrote. It knows nothing
about the session; ``session.py`` runs ``run_scan`` in a background thread.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Callable, Sequence

log = logging.getLogger("tabapp")

AUDIVERIS_URL = "https://github.com/Audiveris/audiveris/releases/latest"
SCAN_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")

_RESULT_SUFFIXES = (".mxl", ".musicxml", ".xml")
_TAIL_LINES = 20
# Without this flag Windows opens a console window for the scanner (and for taskkill).
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# Audiveris names each step it starts in a "StepMonitoring ... | STEP" line.
_STEP_TEXT = {
    "LOAD": "Loading the page…",
    **dict.fromkeys(("BINARY", "SCALE", "GRID"), "Finding the staves…"),
    "HEADERS": "Reading clefs and key…",
    **dict.fromkeys(("STEM_SEEDS", "BEAMS", "LEDGERS", "HEADS", "STEMS", "REDUCTION", "CUE_BEAMS"),
                    "Reading the notes…"),
    "TEXTS": "Reading text…",
    **dict.fromkeys(("MEASURES", "CHORDS", "CURVES", "SYMBOLS", "LINKS", "RHYTHMS"),
                    "Working out the rhythm…"),
    "PAGE": "Putting the page together…",
}


class ScanError(Exception):
    """A scan failed; the message is written for the player and is safe to show."""


def find_audiveris(configured: str = "") -> Path | None:
    """The Audiveris program to run, or ``None`` when it is not on this computer.

    Returns the first existing file among: ``configured`` (when non-empty),
    ``$AUDIVERIS_EXE``, the usual install folders under ``%ProgramFiles%``,
    ``%ProgramFiles(x86)%`` and ``%LOCALAPPDATA%\\Programs``, and ``Audiveris`` on
    the ``PATH``. Unset environment variables are skipped. The file system is
    checked on every call, so the answer follows installs and uninstalls.
    """
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    if os.environ.get("AUDIVERIS_EXE"):
        candidates.append(os.environ["AUDIVERIS_EXE"])
    for var, rel in (("ProgramFiles", ("Audiveris", "Audiveris.exe")),
                     ("ProgramFiles(x86)", ("Audiveris", "Audiveris.exe")),
                     ("LOCALAPPDATA", ("Programs", "Audiveris", "Audiveris.exe"))):
        if os.environ.get(var):
            candidates.append(str(Path(os.environ[var], *rel)))
    for candidate in candidates:
        if Path(candidate).is_file():
            return Path(candidate)
    found = shutil.which("Audiveris")
    return Path(found) if found else None


def audiveris_command(exe: Path, src: Path, out_dir: Path) -> list[str]:
    """The headless Audiveris command that transcribes ``src`` and writes ``.mxl`` below ``out_dir``."""
    return [str(exe), "-batch", "-transcribe", "-export", "-output", str(out_dir), "--", str(src)]


def progress_message(line: str) -> str | None:
    """Short progress text for one scanner output line, or ``None`` to keep the current text."""
    if "StepMonitoring" in line:
        return _STEP_TEXT.get(_detail(line), "Working…")
    if "exported to" in line:
        return "Finishing…"
    return None


def _detail(line: str) -> str:
    """The human-readable part of an Audiveris log line: the text after the last ``" | "``.

    A line without that separator (e.g. from another program) is returned whole.
    """
    return line.rsplit(" | ", 1)[-1].strip()


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop ``proc`` and every process it started, then wait for it.

    On Windows Audiveris.exe is only a launcher for a Java process, and killing the
    launcher alone would leave Java running (and holding the output pipe), so the
    whole tree is killed with ``taskkill /T``.
    """
    if proc.poll() is None:
        if sys.platform == "win32":
            try:
                result = subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=_NO_WINDOW, check=False, timeout=60)
                failed = result.returncode != 0
            except (OSError, subprocess.SubprocessError):
                log.exception("taskkill could not stop the scanner")
                failed = True
            if failed and proc.poll() is None:
                proc.kill()  # at least the process we started
        else:
            proc.kill()
    proc.wait()


def run_scan(command: Sequence[str], out_dir: Path, *, timeout: float = 1800.0,
             on_output: Callable[[str], None] | None = None,
             on_start: Callable[[subprocess.Popen], None] | None = None) -> list[Path]:
    """Run the scanner ``command`` and return the MusicXML files it wrote below ``out_dir``.

    Each non-blank output line, stripped, is passed to ``on_output`` (from a reader
    thread). ``on_start`` receives the process as soon as it runs, so a caller can stop
    it early with ``kill_tree``. Success is judged by the files, not by the exit code,
    which Audiveris does not document. The files come in natural order of their
    path relative to ``out_dir`` (``mvt2`` before ``mvt10``). Raises ``ScanError`` when
    the scanner cannot start, takes longer than ``timeout`` seconds (it is then
    stopped), or writes no music.
    """
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            list(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace", creationflags=_NO_WINDOW)
    except OSError as e:
        raise ScanError(f"The scanner could not be started: {e.strerror or e}") from e
    tail: deque[str] = deque(maxlen=_TAIL_LINES)

    def read() -> None:
        # The pipe must be drained to the end, or a chatty scanner would block on a full pipe.
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            tail.append(line)
            if on_output is not None:
                try:
                    on_output(line)
                except Exception:
                    log.exception("scan output handler failed")

    reader = threading.Thread(target=read, name="scan-output", daemon=True)
    try:
        reader.start()
        if on_start is not None:
            on_start(proc)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        raise ScanError("The scanner took too long and was stopped.") from None
    except BaseException:
        # Whatever went wrong (a failing on_start, Ctrl+C, a bug), the scanner must not
        # outlive this call: nobody else holds the process to stop it.
        kill_tree(proc)
        raise
    finally:
        # A surviving grandchild could keep the pipe open; never wait forever for it.
        if reader.ident is not None:  # started
            reader.join(timeout=5)
        if not reader.is_alive():
            proc.stdout.close()
    log.info("scanner exited with code %s", proc.returncode)

    files = [p for p in out_dir.rglob("*") if p.is_file() and p.suffix.lower() in _RESULT_SUFFIXES]
    if not files:
        message = "The scanner did not find any music in this file."
        if tail:
            message += "\n" + "\n".join(_detail(line) for line in tail)
        raise ScanError(message)
    return sorted(files, key=lambda p: _natural_key(p.relative_to(out_dir).as_posix()))


def _natural_key(text: str) -> list[str | int]:
    """Sort key in which runs of digits compare as numbers: "mvt2" < "mvt10"."""
    # re.split with a group alternates text and digits, so equal positions hold equal types.
    # isdecimal() matches exactly what \d matched (isdigit() would also accept "²").
    return [int(part) if part.isdecimal() else part.lower() for part in re.split(r"(\d+)", text)]
