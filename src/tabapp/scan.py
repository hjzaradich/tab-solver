"""Running the external program Audiveris to turn a scanned page into MusicXML.

This module knows how to find Audiveris, build its command lines, run it with a
time limit, stop it (with every process it started), turn its log lines into
short progress text and a ``ScanReport`` (sheets, invalid sheets, staff-line
spacing, staves without a clef), and collect the MusicXML files it wrote.
``transcribe`` runs a whole scan: one Audiveris run, plus a second, export-only
run that saves the good sheets when one sheet without music spoiled the first.
It knows nothing about the session; ``session.py`` runs ``transcribe`` in a
background thread.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

log = logging.getLogger("tabapp")

AUDIVERIS_URL = "https://github.com/Audiveris/audiveris/releases/latest"
SCAN_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")

_RESULT_SUFFIXES = (".mxl", ".musicxml", ".xml")
_TAIL_LINES = 8
_NO_MUSIC = "The scanner did not find any music in this file."
_NO_STAFF_LINES = "It could not find staff lines: the picture may be too small, blurred or tilted."
# WHY: Audiveris starts a new "movement" at every indented system and exports each
# movement of a page to the SAME file name, so all but the last were silently lost
# (a phone photo kept 5 of its 15 bars). With indentations ignored a page is one score.
NO_MOVEMENT_SPLIT = "org.audiveris.omr.sheet.ProcessingSwitches.indentations=false"
# Java stack-trace lines, which mean nothing to a player: "at …", "java.…", "Caused by…", "... 12 more".
_TRACE_LINE = re.compile(r"(at |java\.|Caused by|\.\.\. \d+ more)")
_SHEETS = re.compile(r"(\d+) sheets in ")
_INVALID_SHEET = re.compile(r"Sheet \S*#(\d+) flagged as invalid")
_INTERLINE = re.compile(r"Scale\{.*?interline\(\s*\d+\s*,\s*(\d+)\s*,\s*\d+\s*\)")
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
    """A scan failed; the message is written for the player and is safe to show.

    ``output`` holds every non-blank output line the scanner printed (stripped), so a
    caller can still read its report after a failure; it is empty when the scanner
    never ran.
    """

    def __init__(self, message: str, output: Iterable[str] = ()) -> None:
        super().__init__(message)
        self.output: list[str] = list(output)


class NoMusicError(ScanError):
    """The scanner ran but wrote no MusicXML ("The scanner did not find any music…")."""


@dataclass(frozen=True)
class ScanReport:
    """What the scanner's log says about the page, read by ``read_scan_output``.

    ``sheets`` is the number of sheets (pictures or pages) in the input, ``None`` when
    the log does not say (Audiveris only says so for more than one). ``interline`` is
    the typical distance between staff lines, in pixels, on the first sheet.
    """

    sheets: int | None
    invalid_sheets: tuple[int, ...]
    interline: int | None
    clefless_staves: int

    @property
    def valid_sheets(self) -> tuple[int, ...]:
        """The sheet numbers not flagged as invalid; ``()`` when the sheet count is unknown."""
        if self.sheets is None:
            return ()
        return tuple(n for n in range(1, self.sheets + 1) if n not in self.invalid_sheets)


@dataclass(frozen=True)
class ScanResult:
    """A finished transcription: MusicXML ``files`` (natural order), the first run's
    ``report``, and the sheets the salvage run left out (``()`` normally)."""

    files: list[Path]
    report: ScanReport
    skipped_sheets: tuple[int, ...]


def find_audiveris(configured: str = "") -> Path | None:
    """The Audiveris program to run, or ``None`` when it is not on this computer.

    Returns the first existing file among: ``configured`` (when non-empty),
    ``$AUDIVERIS_EXE``, the usual install folders under ``%ProgramFiles%``,
    ``%ProgramFiles(x86)%`` and ``%LOCALAPPDATA%\\Programs``, and ``Audiveris`` on
    the ``PATH`` (a ``.exe`` only, see ``which_program``). Unset environment variables are skipped. The file system is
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
    return which_program("Audiveris")


def which_program(name: str) -> Path | None:
    """The program ``name`` found on the ``PATH``, or ``None``; on Windows only a ``.exe``.

    WHY: on Windows ``shutil.which`` also accepts ``.cmd``/``.bat`` files (any ``PATHEXT``
    suffix) and searches the current folder first, so a script lying next to the app could
    otherwise be run in place of the program.
    """
    found = shutil.which(name)
    if not found:
        return None
    if sys.platform == "win32" and Path(found).suffix.lower() != ".exe":
        return None
    return Path(found)


def audiveris_command(exe: Path, src: Path, out_dir: Path) -> list[str]:
    """The headless Audiveris command that transcribes ``src`` and writes ``.mxl`` below ``out_dir``.

    Audiveris also saves its work as ``<out_dir>/<stem>.omr`` (used by the salvage run).
    """
    return [str(exe), "-batch", "-transcribe", "-export", "-output", str(out_dir),
            "-constant", NO_MOVEMENT_SPLIT, "--", str(src)]


def audiveris_export_command(exe: Path, book: Path, out_dir: Path, sheets: Sequence[int]) -> list[str]:
    """The Audiveris command that only exports ``sheets`` of an already transcribed ``.omr`` ``book``."""
    return [str(exe), "-batch", "-export", "-output", str(out_dir), "-sheets", *map(str, sheets),
            "-constant", NO_MOVEMENT_SPLIT, "--", str(book)]


def progress_message(line: str) -> str | None:
    """Short progress text for one scanner output line, or ``None`` to keep the current text."""
    if "StepMonitoring" in line:
        return _STEP_TEXT.get(_detail(line), "Working…")
    # The export-only salvage run prints no steps, only "Exporting sheet…" and "exported to".
    if "exported to" in line or "Exporting sheet" in line:
        return "Finishing…"
    return None


def read_scan_output(lines: Iterable[str]) -> ScanReport:
    """The ``ScanReport`` in the scanner's output ``lines`` (any order of lines is fine)."""
    sheets: int | None = None
    invalid: set[int] = set()
    interline: int | None = None
    clefless = 0
    for line in lines:
        if sheets is None and (m := _SHEETS.search(line)):
            sheets = int(m.group(1))
        if m := _INVALID_SHEET.search(line):
            invalid.add(int(m.group(1)))
        if interline is None and (m := _INTERLINE.search(line)):
            interline = int(m.group(1))
        if "no recognized header clef" in line:
            clefless += 1
    return ScanReport(sheets=sheets, invalid_sheets=tuple(sorted(invalid)), interline=interline,
                      clefless_staves=clefless)


def _no_music_message(lines: Sequence[str]) -> str:
    """The player's error text when no music came out: a lead sentence and a short, clean log tail."""
    parts = [_NO_MUSIC]
    if any("No regularly spaced lines found" in line for line in lines):
        parts.append(_NO_STAFF_LINES)
    details = [d for d in (_detail(line) for line in lines) if not _TRACE_LINE.match(d)]
    # Repeats are dropped keeping the LAST copy, since the tail is about how the run ended.
    unique = list(dict.fromkeys(reversed(details)))[::-1]
    parts.extend(unique[-_TAIL_LINES:])
    return "\n".join(parts)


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
    the scanner cannot start or takes longer than ``timeout`` seconds (it is then
    stopped), and ``NoMusicError`` when it writes no music; the error's ``output``
    holds the lines printed so far.
    """
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            list(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace", creationflags=_NO_WINDOW)
    except OSError as e:
        raise ScanError(f"The scanner could not be started: {e.strerror or e}") from e
    # Every line is kept (not only a tail): the report needs lines from the start of the run.
    lines: list[str] = []

    def read() -> None:
        # The pipe must be drained to the end, or a chatty scanner would block on a full pipe.
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            lines.append(line)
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
        raise ScanError("The scanner took too long and was stopped.", list(lines)) from None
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
        output = list(lines)  # a copy: a reader that outlived the join may still append
        raise NoMusicError(_no_music_message(output), output)
    return sorted(files, key=lambda p: _natural_key(p.relative_to(out_dir).as_posix()))


def transcribe(command: Sequence[str], export_command: Callable[[Path, Sequence[int]], Sequence[str]],
               out_dir: Path, *, timeout: float = 1800.0,
               on_output: Callable[[str], None] | None = None,
               on_start: Callable[[subprocess.Popen], None] | None = None) -> ScanResult:
    """Run the scanner ``command`` and, if one bad sheet spoiled it, salvage the good ones.

    The first run is ``run_scan(command, out_dir, …)``. When it finds no music but its
    log names at least one valid and one invalid sheet, and it saved its work as a
    ``.omr`` book directly in ``out_dir``, a second, export-only run
    ``export_command(book, valid_sheets)`` writes the good sheets. Each run has the
    full ``timeout``; ``on_output`` and ``on_start`` serve both runs (``on_start`` is
    called once per process, so a caller can always stop the running one). Raises the
    first run's ``ScanError`` when there is nothing to salvage or the salvage fails.
    """
    out_dir = Path(out_dir)
    lines: list[str] = []

    def collect(line: str) -> None:
        lines.append(line)
        if on_output is not None:
            on_output(line)

    try:
        files = run_scan(command, out_dir, timeout=timeout, on_output=collect, on_start=on_start)
        return ScanResult(files, read_scan_output(lines), ())
    except NoMusicError as first:
        report = read_scan_output(first.output)
        # WHY: Audiveris aborts the whole book when one sheet has no staves (a phone
        # JPEG's hidden preview picture, a PDF title page), but it has already saved
        # the book with the good sheets transcribed; exporting just those works.
        books = sorted(out_dir.glob("*.omr"))
        if not (report.valid_sheets and report.invalid_sheets and books):
            raise
        log.info("salvaging sheets %s of %s; skipping %s", report.valid_sheets, books[0].name,
                 report.invalid_sheets)
        try:
            files = run_scan(export_command(books[0], report.valid_sheets), out_dir, timeout=timeout,
                             on_output=on_output, on_start=on_start)
        except ScanError as second:
            log.warning("the salvage run failed too: %s", str(second).split("\n", 1)[0])
            raise first from None
        return ScanResult(files, report, report.invalid_sheets)


def _natural_key(text: str) -> list[str | int]:
    """Sort key in which runs of digits compare as numbers: "mvt2" < "mvt10"."""
    # re.split with a group alternates text and digits, so equal positions hold equal types.
    # isdecimal() matches exactly what \d matched (isdigit() would also accept "²").
    return [int(part) if part.isdecimal() else part.lower() for part in re.split(r"(\d+)", text)]
