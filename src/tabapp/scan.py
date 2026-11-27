"""Running the external scanning programs that turn a scanned page into MusicXML.

Two programs can read a page: **homr** (reads photos of sheet music best) and
**Audiveris** (reads PDFs and clean scans). This module knows how to find each,
build its command lines, run it with a time limit, stop it (with every process it
started), turn its log lines into short progress text and collect the MusicXML
files it wrote. ``engine_order`` decides which program reads a file, and in which
order they are tried; ``first_reading`` runs them in that order until one
succeeds.

For Audiveris there is more: a ``ScanReport`` read from its log (sheets, invalid
sheets, staff-line spacing, staves without a clef, bars lost on the way out), and
``transcribe``, which runs a whole Audiveris scan: one run; a second reading with
looser staff-line settings when the first could not read every clef (the sign of
a page that bends, as in a photo of an open book); and an export-only run that
saves the good sheets when one sheet without music spoiled the first.
``transcribe_homr`` is homr's whole scan: one run.

It knows nothing about the session; ``session.py`` runs ``first_reading`` in a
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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable, Sequence

log = logging.getLogger("tabapp")

AUDIVERIS_URL = "https://github.com/Audiveris/audiveris/releases/latest"
HOMR_URL = "https://github.com/liebharc/homr"
SCAN_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")

#: The scanning programs, by id, with the name the player sees.
ENGINE_NAMES = {"homr": "homr", "audiveris": "Audiveris"}
#: What the "which program reads my pages" setting can be.
ENGINE_CHOICES = ("auto", "homr", "audiveris")
# WHY this order: on the owner's phone photo homr put 109 of 110 printed notes in the
# right place and Audiveris 87 (docs/DECISIONS.md, "A second scanner"), so homr reads
# pictures first. homr reads one staff at a time and was only tried on a one-page PDF,
# so Audiveris, which is built for whole scores, keeps PDFs. The other program is the
# fallback either way.
_AUTO_ORDER = {True: ("audiveris", "homr"), False: ("homr", "audiveris")}  # key: is it a PDF?

_RESULT_SUFFIXES = (".mxl", ".musicxml", ".xml")
_TAIL_LINES = 8
_NO_MUSIC = "The scanner did not find any music in this file."
_NO_STAFF_LINES = "It could not find staff lines: the picture may be too small, blurred or tilted."
_STOPPED_EARLY = "The scanner stopped before it had read the whole file."
_HOMR_FAILED = "homr stopped with an error."
# What homr prints for a page on which it finds no music.
_HOMR_NO_MUSIC = "No noteheads or clefs found"
# WHY: Audiveris starts a new "movement" at every indented system and exports each
# movement of a page to the SAME file name, so all but the last were silently lost
# (a phone photo kept 5 of its 15 bars). With indentations ignored a page is one score.
NO_MOVEMENT_SPLIT = "org.audiveris.omr.sheet.ProcessingSwitches.indentations=false"
# WHY: Audiveris 5.11 crashes while writing out a bar whose crescendo/diminuendo hairpin
# hangs on a chord it could not place in time ("Error visiting Measure{#5}", a
# NullPointerException in PartwiseBuilder$WedgeIterators) and then leaves the WHOLE bar out
# of the file. Tab has no use for hairpins, so none is ever built: no hairpin is 1000
# staff-line spaces long.
NO_HAIRPINS = ("org.audiveris.omr.sheet.curve.WedgesBuilder.minLengthLow=1000",
               "org.audiveris.omr.sheet.curve.WedgesBuilder.minLengthHigh=1000")
# WHY: on a photo of an open book the staff lines bend near the spine. With its normal
# limits Audiveris drops the bent stretch of each line, so the staff "starts" to the right
# of its clef: no clef, no key, and every note left of that point is thrown away (the
# owner's page lost the first notes of each row). The first two values let a staff line
# slope and turn far more than a flat scan ever does (defaults 0.025 and 0.1); the third
# accepts a bar line with a bigger break in it (default 0.6 of a line space), which found
# the two bar lines a tilted page had hidden. They are used for a second reading only, and
# only after a first one missed a clef, so a flat scan is always read with the defaults.
CURVED_PAGE = ("org.audiveris.omr.sheet.grid.LinesRetriever.maxSlopeDiff=0.3",
               "org.audiveris.omr.sheet.grid.LinesRetriever.maxFilamentRotation=0.5",
               "org.audiveris.omr.sheet.grid.StaffProjector.gapThreshold=1.2")
# Stack-trace lines, which mean nothing to a player. Java (Audiveris): "at …", "java.…",
# "Caused by…", "... 12 more". Python (homr): "Traceback (most recent call last):" and the
# rows of ^ and ~ under a source line; its 'File "…", line N' lines are dropped together
# with the source line after each (see _tail).
_TRACE_LINE = re.compile(r"(at |java\.|Caused by|\.\.\. \d+ more|Traceback \(most recent call last\)|[\^~ ]+$)")
_SHEETS = re.compile(r"(\d+) sheets in ")
_INVALID_SHEET = re.compile(r"Sheet \S*#(\d+) flagged as invalid")
_LOST_MEASURE = re.compile(r"Error visiting Measure\{#(\d+)\}")
_INTERLINE = re.compile(r"Scale\{.*?interline\(\s*\d+\s*,\s*(\d+)\s*,\s*\d+\s*\)")
# homr numbers the rows of music ("staff images") from 0.
_HOMR_ROW = re.compile(r"Running TrOmr inference on staff image (\d+)")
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
    ``lost_measures`` are the bar numbers Audiveris failed to write out; those bars
    are missing from its result.
    """

    sheets: int | None
    invalid_sheets: tuple[int, ...]
    interline: int | None
    clefless_staves: int
    lost_measures: tuple[int, ...] = ()

    @property
    def valid_sheets(self) -> tuple[int, ...]:
        """The sheet numbers not flagged as invalid; ``()`` when the sheet count is unknown."""
        if self.sheets is None:
            return ()
        return tuple(n for n in range(1, self.sheets + 1) if n not in self.invalid_sheets)


@dataclass(frozen=True)
class ScanResult:
    """A finished transcription: MusicXML ``files`` (natural order), the ``report`` of
    the reading that produced them, and the sheets without music that were left out
    (``()`` normally). ``engine`` is the program that read the page (a key of
    ``ENGINE_NAMES``); ``fallback_from`` is the program that was tried first and
    failed, when there was one."""

    files: list[Path]
    report: ScanReport
    skipped_sheets: tuple[int, ...]
    engine: str = "audiveris"
    fallback_from: str | None = None


@dataclass(frozen=True)
class Attempt:
    """One program's go at reading a page: ``run()`` returns its ``ScanResult`` or raises ``ScanError``."""

    engine: str
    run: Callable[[], ScanResult]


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


def find_homr(configured: str = "") -> Path | None:
    """The homr program to run, or ``None`` when it is not on this computer.

    Returns the first existing file among: ``configured`` (when non-empty), ``$HOMR_EXE``,
    ``%LOCALAPPDATA%\\Programs\\homr\\Scripts\\homr.exe`` (the folder the README's install
    commands use), ``%USERPROFILE%\\.local\\bin\\homr.exe`` (where ``uv tool install`` puts
    it), and ``homr`` on the ``PATH`` (a ``.exe`` only, see ``which_program``). Unset
    environment variables are skipped. The file system is checked on every call.
    """
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    if os.environ.get("HOMR_EXE"):
        candidates.append(os.environ["HOMR_EXE"])
    for var, rel in (("LOCALAPPDATA", ("Programs", "homr", "Scripts", "homr.exe")),
                     ("USERPROFILE", (".local", "bin", "homr.exe"))):
        if os.environ.get(var):
            candidates.append(str(Path(os.environ[var], *rel)))
    for candidate in candidates:
        if Path(candidate).is_file():
            return Path(candidate)
    return which_program("homr")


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


def audiveris_command(exe: Path, src: Path, out_dir: Path, *, curved: bool = False,
                      sheets: Sequence[int] = ()) -> list[str]:
    """The headless Audiveris command that transcribes ``src`` and writes ``.mxl`` below ``out_dir``.

    Audiveris also saves its work as ``<out_dir>/<stem>.omr`` (used by the salvage run).
    ``curved`` adds the looser staff-line settings for a page that bends (``CURVED_PAGE``);
    ``sheets`` limits the run to those sheet numbers (all of them when empty).
    """
    constants = (NO_MOVEMENT_SPLIT, *NO_HAIRPINS, *(CURVED_PAGE if curved else ()))
    return [str(exe), "-batch", "-transcribe", "-export", "-output", str(out_dir),
            *(["-sheets", *map(str, sheets)] if sheets else []),
            *(arg for constant in constants for arg in ("-constant", constant)), "--", str(src)]


def audiveris_export_command(exe: Path, book: Path, out_dir: Path, sheets: Sequence[int]) -> list[str]:
    """The Audiveris command that only exports ``sheets`` of an already transcribed ``.omr`` ``book``."""
    return [str(exe), "-batch", "-export", "-output", str(out_dir), "-sheets", *map(str, sheets),
            "-constant", NO_MOVEMENT_SPLIT, "--", str(book)]


def homr_command(exe: Path, src: Path) -> list[str]:
    """The homr command that reads ``src``; homr writes ``<stem>.musicxml`` NEXT TO ``src``.

    So ``src`` must lie in a folder of its own, which is then the scan's output folder.
    """
    # WHY --no-title: finding the piece's title takes seconds of text recognition, and
    # the app shows the file's name, never the title.
    return [str(exe), "--no-title", str(src)]


def engine_order(suffix: str, choice: str, found: Iterable[str]) -> list[str]:
    """The programs to try on a file with ``suffix``, best first; ``[]`` when none can.

    ``choice`` is one of ``ENGINE_CHOICES``: a program's id means "only that one";
    ``"auto"`` means homr first for pictures and Audiveris first for PDFs, each with the
    other as its fallback. ``found`` are the ids of the programs on this computer;
    the others are left out.
    """
    wanted = _AUTO_ORDER[suffix.lower() == ".pdf"] if choice == "auto" else (choice,)
    have = set(found)
    return [engine for engine in wanted if engine in have]


def progress_message(line: str) -> str | None:
    """Short progress text for one scanner output line, or ``None`` to keep the current text."""
    if "StepMonitoring" in line:
        return _STEP_TEXT.get(_detail(line), "Working…")
    # The export-only salvage run prints no steps, only "Exporting sheet…" and "exported to".
    if "exported to" in line or "Exporting sheet" in line:
        return "Finishing…"
    # homr: it finds the staves on the whole page, then reads them one row at a time.
    if line.startswith("Starting Inference"):
        return "Finding the staves…"
    if m := _HOMR_ROW.match(line):
        return f"Reading row {int(m.group(1)) + 1}…"
    if line.startswith("Result was written to"):
        return "Finishing…"
    return None


def read_scan_output(lines: Iterable[str]) -> ScanReport:
    """The ``ScanReport`` in the scanner's output ``lines`` (any order of lines is fine)."""
    sheets: int | None = None
    invalid: set[int] = set()
    interline: int | None = None
    clefless = 0
    lost: set[int] = set()
    for line in lines:
        if sheets is None and (m := _SHEETS.search(line)):
            sheets = int(m.group(1))
        if m := _INVALID_SHEET.search(line):
            invalid.add(int(m.group(1)))
        if interline is None and (m := _INTERLINE.search(line)):
            interline = int(m.group(1))
        if "no recognized header clef" in line:
            clefless += 1
        if m := _LOST_MEASURE.search(line):
            lost.add(int(m.group(1)))
    return ScanReport(sheets=sheets, invalid_sheets=tuple(sorted(invalid)), interline=interline,
                      clefless_staves=clefless, lost_measures=tuple(sorted(lost)))


def _no_music_message(lines: Sequence[str]) -> str:
    """The player's error text when no music came out: a lead sentence and a short, clean log tail."""
    parts = [_NO_MUSIC]
    if any("No regularly spaced lines found" in line for line in lines):
        parts.append(_NO_STAFF_LINES)
    return "\n".join(parts + _tail(lines))


def _failure_message(lead: str, lines: Sequence[str]) -> str:
    """The player's error text for a run that failed in another way: ``lead`` and the clean log tail."""
    return "\n".join([lead] + _tail(lines))


def _tail(lines: Sequence[str]) -> list[str]:
    """The last few output lines worth showing: no stack traces, no repeats."""
    details = []
    after_file_line = False
    for detail in map(_detail, lines):
        if after_file_line:  # the source line Python prints under 'File "…", line N, in f'
            after_file_line = False
            continue
        if detail.startswith('File "'):
            after_file_line = True
        elif not _TRACE_LINE.match(detail):
            details.append(detail)
    # Repeats are dropped keeping the LAST copy, since the tail is about how the run ended.
    unique = list(dict.fromkeys(reversed(details)))[::-1]
    return unique[-_TAIL_LINES:]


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
             on_start: Callable[[subprocess.Popen], None] | None = None,
             need_clean_exit: bool = False) -> list[Path]:
    """Run the scanner ``command`` and return the MusicXML files it wrote below ``out_dir``.

    Each non-blank output line, stripped, is passed to ``on_output`` (from a reader
    thread). ``on_start`` receives the process as soon as it runs, so a caller can stop
    it early with ``kill_tree``. Success is judged by the files, not by the exit code,
    which Audiveris does not document; with ``need_clean_exit`` a non-zero exit code is a
    failure even when files were written (homr writes one file per page as it goes and
    exits 1 when a later page fails, so its files alone prove nothing). The files come
    in natural order of their path relative to ``out_dir`` (``mvt2`` before ``mvt10``).
    Raises ``ScanError`` when the scanner cannot start, takes longer than ``timeout``
    seconds (it is then stopped) or, with ``need_clean_exit``, stops with an error after
    writing something; and ``NoMusicError`` when it writes no music. The error's
    ``output`` holds the lines printed so far.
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
    if need_clean_exit and proc.returncode != 0:
        output = list(lines)
        raise ScanError(_failure_message(_STOPPED_EARLY, output), output)
    return sorted(files, key=lambda p: _natural_key(p.relative_to(out_dir).as_posix()))


def transcribe(command: Sequence[str], export_command: Callable[[Path, Sequence[int]], Sequence[str]],
               out_dir: Path, *, retry_command: Callable[[Path, Sequence[int]], Sequence[str]] | None = None,
               timeout: float = 1800.0,
               on_output: Callable[[str], None] | None = None,
               on_start: Callable[[subprocess.Popen], None] | None = None,
               on_retry: Callable[[], None] | None = None) -> ScanResult:
    """Run the scanner ``command``; read a bent page a second time; salvage a spoiled book.

    The first run is ``run_scan(command, out_dir, …)``. Then, in this order:

    - **Second reading.** When the first run's log says a staff has no readable clef and
      ``retry_command`` is given, ``on_retry()`` is called and
      ``retry_command(folder, sheets)`` is run, where ``folder`` is a new folder next to
      ``out_dir`` (``<out_dir>-curved``) and ``sheets`` are the first run's valid sheets
      when it flagged some as invalid, else ``()`` for all. Its result is used when it
      wrote music and left fewer staves without a clef; otherwise it is forgotten.
    - **Salvage.** When the first run found no music but its log names at least one valid
      and one invalid sheet, and it saved its work as a ``.omr`` book directly in
      ``out_dir``, the export-only run ``export_command(book, valid_sheets)`` writes the
      good sheets. (Not needed when the second reading was used.)

    Each run has the full ``timeout``; ``on_output`` and ``on_start`` serve every run
    (``on_start`` is called once per process, so a caller can always stop the running
    one). Raises the first run's ``ScanError`` when it found no music and neither a
    second reading nor a salvage run produced any.
    """
    out_dir = Path(out_dir)

    def run(cmd: Sequence[str], folder: Path, lines: list[str]) -> list[Path]:
        def collect(line: str) -> None:
            lines.append(line)
            if on_output is not None:
                on_output(line)

        return run_scan(cmd, folder, timeout=timeout, on_output=collect, on_start=on_start)

    lines: list[str] = []
    failure: NoMusicError | None = None
    files: list[Path] = []
    try:
        files = run(command, out_dir, lines)
        report = read_scan_output(lines)
    except NoMusicError as e:
        failure = e
        report = read_scan_output(e.output)
    # WHY: Audiveris aborts the whole book when one sheet has no staves (a phone JPEG's
    # hidden preview picture, a PDF title page), but it has already saved the book with
    # the good sheets transcribed; exporting just those works.
    books = sorted(out_dir.glob("*.omr")) if failure is not None else []
    if failure is not None and not (report.valid_sheets and report.invalid_sheets and books):
        raise failure
    skipped = report.invalid_sheets if failure is not None else ()

    if retry_command is not None and report.clefless_staves > 0:
        again = _second_reading(retry_command, out_dir, report, run, on_retry)
        if again is not None:
            return ScanResult(again[0], again[1], skipped)

    if failure is not None:
        log.info("salvaging sheets %s of %s; skipping %s", report.valid_sheets, books[0].name,
                 report.invalid_sheets)
        exported: list[str] = []
        try:
            files = run(export_command(books[0], report.valid_sheets), out_dir, exported)
        except ScanError as second:
            log.warning("the salvage run failed too: %s", str(second).split("\n", 1)[0])
            raise failure from None
        # The export run is where a bar can get lost; everything else was found by the first run.
        report = replace(report, lost_measures=read_scan_output(exported).lost_measures)
    return ScanResult(files, report, skipped)


def transcribe_homr(command: Sequence[str], out_dir: Path, *, timeout: float = 1800.0,
                    on_output: Callable[[str], None] | None = None,
                    on_start: Callable[[subprocess.Popen], None] | None = None) -> ScanResult:
    """Run the homr ``command`` (``homr_command``) whose input lies in ``out_dir``.

    One run, no second reading and no salvage: homr straightens a bent page itself.
    Its report is empty, since homr's log says nothing ``ScanReport`` records. Raises
    as ``run_scan`` does, with these differences: a non-zero exit code is a failure even
    when a file was written (a PDF of which only the first pages were read), and a run
    that wrote nothing without saying "No noteheads or clefs found" (homr's words for a
    page without music) raises a plain ``ScanError`` "homr stopped with an error.", since
    it failed for another reason (its model files could not be downloaded, say).
    """
    try:
        files = run_scan(command, out_dir, timeout=timeout, on_output=on_output, on_start=on_start,
                         need_clean_exit=True)
    except NoMusicError as e:
        if any(_HOMR_NO_MUSIC in line for line in e.output):
            raise
        raise ScanError(_failure_message(_HOMR_FAILED, e.output), e.output) from None
    report = ScanReport(sheets=None, invalid_sheets=(), interline=None, clefless_staves=0)
    return ScanResult(files, report, (), engine="homr")


def first_reading(attempts: Sequence[Attempt],
                  on_fallback: Callable[[str, str], None] | None = None,
                  stopped: Callable[[], bool] | None = None) -> ScanResult:
    """Run ``attempts`` in order and return the first result; a later one names the first in ``fallback_from``.

    When an attempt raises ``ScanError`` and another follows, ``on_fallback(failed,
    next)`` is called with the two programs' ids and the next one is run. When the last
    one fails too, ITS error is raised: the player reads about the program that was
    tried last. ``stopped()`` is asked after every failure: when it says True the
    failure is raised at once and no other program is started. WHY: a program that was
    killed because the app is closing "fails" too, and must not be answered by starting
    the other one. ``attempts`` must not be empty.
    """
    for i, attempt in enumerate(attempts):
        try:
            result = attempt.run()
        except ScanError as e:
            if i + 1 == len(attempts) or (stopped is not None and stopped()):
                raise
            following = attempts[i + 1].engine
            log.warning("%s could not read the page (%s); trying %s", ENGINE_NAMES[attempt.engine],
                        str(e).split("\n", 1)[0], ENGINE_NAMES[following])
            if on_fallback is not None:
                on_fallback(attempt.engine, following)
            continue
        log.info("the page was read by %s", ENGINE_NAMES[attempt.engine])
        return replace(result, engine=attempt.engine,
                       fallback_from=attempts[0].engine if i > 0 else None)
    raise ValueError("no scanning program to try")


def _second_reading(retry_command: Callable[[Path, Sequence[int]], Sequence[str]], out_dir: Path,
                    first: ScanReport, run: Callable[[Sequence[str], Path, list[str]], list[Path]],
                    on_retry: Callable[[], None] | None) -> tuple[list[Path], ScanReport] | None:
    """Read the page again with the curved-page settings; ``None`` unless that went better.

    "Better" means it wrote music and left fewer staves without a clef than ``first``: a
    staff whose clef is found is a staff that was followed all the way to its left end.
    """
    folder = out_dir.with_name(out_dir.name + "-curved")
    sheets = first.valid_sheets if first.invalid_sheets else ()
    log.info("the first reading left %d staves without a clef; reading again with the curved-page settings",
             first.clefless_staves)
    if on_retry is not None:
        on_retry()
    lines: list[str] = []
    try:
        files = run(retry_command(folder, sheets), folder, lines)
    except ScanError as e:
        log.warning("the second reading failed: %s", str(e).split("\n", 1)[0])
        return None
    report = read_scan_output(lines)
    if report.clefless_staves >= first.clefless_staves:
        log.info("the second reading was no better (%d staves without a clef); keeping the first",
                 report.clefless_staves)
        return None
    log.info("using the second reading (%d staves without a clef)", report.clefless_staves)
    return files, report


def _natural_key(text: str) -> list[str | int]:
    """Sort key in which runs of digits compare as numbers: "mvt2" < "mvt10"."""
    # re.split with a group alternates text and digits, so equal positions hold equal types.
    # isdecimal() matches exactly what \d matched (isdigit() would also accept "²").
    return [int(part) if part.isdecimal() else part.lower() for part in re.split(r"(\d+)", text)]
