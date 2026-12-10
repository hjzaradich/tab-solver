"""The app's state and the commands that change it: ``Session`` IS the app.

A session holds the instrument, the open document (a plain-XML copy in a private
work folder), the solved score, the part as printed (for the sheet music), the
player's pins and the history of corrections (undo and redo). Every public method takes
one lock, computes the new state completely, and only then swaps it in, so a
command that fails leaves everything as it was. What the page shows is built by
``view()``; the score part of it comes from ``viewmodel``. Scanned pages are read
by homr or Audiveris in a background thread (see "Scanning" below). Corrections to the
music (see "Corrections") edit the session's copy of the file with
``tabsolver.musicxml_edit``. Changes the corrector cannot make are handed to MuseScore
Studio and brought back (see "Editing in MuseScore"; the program itself is run by
``tabapp.musescore``).
"""

from __future__ import annotations

import dataclasses
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from tabsolver.instrument import PRESETS, Instrument
from tabsolver.musicxml import PartReading, list_parts, read_part, strip_tab, to_plain_xml, write_tab
from tabsolver.render import ascii_tab, format_flags
from tabsolver.score import Score, moments
from tabsolver.solver import Solution, solve

from tabapp import __version__, musescore
from tabapp.barcheck import uneven_bars
from tabapp.corrections import INVALID, parse_correction
from tabapp.instrument_config import InstrumentConfig, preset_list
from tabapp.musescore import MUSESCORE_URL, MuseScoreError, convert_command, find_musescore, open_command
from tabapp.notation import NotationLayout, build_notation, notation_layout
from tabapp.project import PROJECT_SUFFIX, ProjectData, load_project, project_bytes
from tabapp.resources import sample_path
from tabapp.scan import (AUDIVERIS_URL, ENGINE_CHOICES, ENGINE_NAMES, HOMR_URL, SCAN_SUFFIXES, Attempt,
                         ScanError, ScanResult, audiveris_command, audiveris_export_command, engine_order,
                         find_audiveris, find_homr, first_reading, homr_command, kill_tree,
                         progress_message, transcribe, transcribe_homr)
from tabapp.settings import Settings
from tabapp.viewmodel import build_score_view

log = logging.getLogger("tabapp")

Pins = dict[int, tuple[int, int]]  # note id -> (string, fret)

_MUSIC_SUFFIXES = (".musicxml", ".xml", ".mxl")
_SOURCE = "source.musicxml"      # the normalised copy every re-read uses
_INCOMING = "incoming.musicxml"  # where a file being opened is checked before it replaces _SOURCE
EXPORT_FORMATS = ("musicxml", "text", "project")
_CONFIG_FIELDS = frozenset(f.name for f in dataclasses.fields(InstrumentConfig))

_SCAN_IDLE = {"state": "idle", "message": "", "file": ""}
_NO_SCANNER = ("Scanning needs one of the free programs homr or Audiveris, and neither was found on this "
               "computer. Install one, then try again. (Scanner… shows where Tab Solver looks.)")
_SCANNER_MISSING = ("The scanner is set to always use {name}, which was not found on this computer. "
                    "Install it, or choose another setting under Scanner….")
# What the Scanner dialog says about each program, and what it calls the three settings.
_SCANNER_ABOUT = {
    "homr": ("Reads photos of sheet music best. homr is a Python package: install it once with the "
             "commands in Tab Solver's README, and Tab Solver finds it by itself."),
    "audiveris": "Reads PDFs and clean scans. Install it once and Tab Solver finds it by itself.",
}
_SCANNER_LINKS = {"homr": ("About homr", HOMR_URL), "audiveris": ("Get Audiveris", AUDIVERIS_URL)}
_ENGINE_LABELS = {"auto": "Automatic: homr for pictures, Audiveris for PDFs",
                  "homr": "Always homr", "audiveris": "Always Audiveris"}
_SCAN_CRASHED = "The scan stopped because of an unexpected problem."
# Audiveris works best with staff lines about 20 pixels apart; below 16 it misreads
# clefs, keys and pitches often enough that the player should be warned.
_SMALL_INTERLINE = 16
_SCAN_START = "Reading the page…"
# Put in front of the progress text while a page that bends is read a second time (see scan.transcribe).
_SECOND_TRY = "Second try, for a curved page. "
# The progress text when the first program failed and the other one starts (see scan.first_reading).
_FALLBACK = "{failed} could not read this page. Trying {following}…"

_MAX_UNDO = 50  # corrections kept for undo
_EDIT_HINT = 'Turn on "Show sheet music" to see what you are correcting.'
_CORRECTION_FAILED = "That correction could not be made: "
_STALE = "The piece changed. Try again."
_KEY_CHANGES_GONE = "This piece had key changes. It now has one key signature throughout; Undo brings them back."
_PINS_GONE = ("The pins of this project were cleared, because it was saved before Tab Solver read its "
              "tab staff.")
_TAB_FOLDED = "This change made the tab staff a copy of the notes, so each note is now read once."
_TAB_FOLDED_PINS = " The pins were cleared, because they no longer pointed at the same notes."
_CLEF_CHANGES_GONE = "This piece had clef changes. It now has one clef throughout; Undo brings them back."
CLEF_HINT = ('With Octave on Auto, "Treble" and "Treble, sounding an octave lower (guitar)" give the same tab; '
             "the choice only changes how the music is drawn.")

_NO_MUSESCORE = ("Editing in MuseScore needs the free program MuseScore Studio, which was not found on this "
                 "computer. Install it, then try again.")
_NOT_EDITING = "Nothing is being edited in MuseScore."
_NO_CHANGES = "No saved changes were found. In MuseScore press Ctrl+S, then try again."
_FROM_MUSESCORE = "MuseScore's result could not be read: "
_LOADED = "Loaded your changes from MuseScore."
_PINS_CLEARED = " Pins were cleared because the notes may have changed."
_FEWER_PARTS = "MuseScore's file has fewer parts; showing part 1."
_NOT_LOADED = "Changes saved in MuseScore were not loaded."
_NOT_OPENED = "MuseScore could not be opened."
_LOCKED = "The piece is open in MuseScore. Load your changes or click Done before correcting it here."
_EXTERNAL_MESSAGES = {
    "idle": "",
    "starting": "Opening the piece in MuseScore…",
    "open": "Editing in MuseScore. Save there with Ctrl+S, then load your changes here.",
}
_EDIT_FILE = "Tab Solver edit.mscz"  # the name MuseScore shows in its window title


class SessionError(Exception):
    """A command failed; the message is written for the player and is safe to show."""


class StaleError(SessionError):
    """The command was made for another version of the music (see ``Session._check_revision``)."""


@dataclass(frozen=True)
class _Document:
    """What the open document is, as opposed to what was computed from it."""

    kind: str                     # "musicxml", "project" or "scan"
    name: str                     # display name, never used as a file name
    original: Path | None = None  # the session's copy of the scanned page a score came from


@dataclass(frozen=True)
class _Loaded:
    """The open document and everything computed from it; replaced whole, never edited."""

    doc: _Document
    parts: tuple[str, ...]
    part: int
    score: Score
    solution: Solution
    solve_ms: int
    # The part as printed, for the sheet music; None when it could not be read. It depends
    # only on the file and the part, so instrument and octave changes keep it.
    notation: NotationLayout | None = None
    # The session revision at which this document was opened. WHY: corrections raise the
    # revision, but the scanned page stays the same, so the page keys its preview on this.
    opened_at: int = 0
    # Which document this is (document.id): changes only when another one is opened.
    document_id: int = 0
    # The part shown has a <transpose> (``PartReading.transposed``). WHY kept: the view must
    # not parse XML, and such a part's octave does not follow its clef (see ``clef_hint``).
    transposed: bool = False


@dataclass(frozen=True)
class _Snapshot:
    """The open piece as it was before a correction (or an undo): its file, pins and part."""

    source: bytes
    pins: Pins
    part: int  # a MuseScore load may have to show another part (see _swap_in)


@dataclass
class _External:
    """One hand-off to MuseScore. Mutable, but only ever changed under the session lock."""

    mscz: Path                            # the file MuseScore edits, inside the work dir
    seen: int | None = None               # its modification time when written, then at each load (ns)
    pid: int | None = None                # MuseScore's window (logged); never stopped by the app
    loads: int = 0                        # numbers the back-<k>.musicxml files
    loading: bool = False                 # a load is converting; a second one is refused


class Session:
    """The whole app state behind one lock. Every command returns the new ``view()``."""

    def __init__(self, settings: Settings | None = None, *, work_dir: Path | None = None,
                 scan_command: Callable[..., list[str]] = audiveris_command,
                 scan_export_command: Callable[[Path, Path, Path, Sequence[int]], list[str]]
                 = audiveris_export_command,
                 scan_homr_command: Callable[[Path, Path], list[str]] = homr_command,
                 musescore_convert_command: Callable[[Path, Path, Path], list[str]] = convert_command,
                 musescore_open_command: Callable[[Path, Path], list[str]] = open_command) -> None:
        """Start from ``settings`` (default: ``Settings.load()``) with an empty document.

        ``work_dir`` (default: a fresh temporary folder) holds the session's copies of
        opened files; ``close()`` removes it. ``scan_command(exe, src, out_dir)`` builds
        Audiveris' command line (and, called with ``curved=True, sheets=...`` as
        ``audiveris_command`` takes them, the second reading's),
        ``scan_export_command(exe, book, out_dir, sheets)`` its salvage run's and
        ``scan_homr_command(exe, src)`` homr's (tests swap in fake programs for all three).
        ``musescore_convert_command(exe, src, dst)`` and ``musescore_open_command(exe, file)``
        build MuseScore's conversion and window command lines (tests use a fake program).
        """
        self._lock = threading.RLock()
        self._settings = settings if settings is not None else Settings.load()
        self._cfg, self._inst = _initial_instrument(self._settings.instrument)
        if work_dir is None:
            self._work_dir = Path(tempfile.mkdtemp(prefix="tabsolver-"))
        else:
            self._work_dir = Path(work_dir)
            self._work_dir.mkdir(parents=True, exist_ok=True)
        self._loaded: _Loaded | None = None
        # Counts versions of the music (each document opened, each correction, undo, redo);
        # commands from the page name the one they were made for (see _check_revision).
        self._revision = 0
        self._document_id = 0  # counts documents opened (not corrections): document.id
        self._notation_failed = 0  # revision whose sheet music failed to show (logged once)
        self._pins: Pins = {}
        self._notices: list[str] = []
        # Corrections: see "Corrections". Both stacks are cleared when a document opens.
        self._undo: list[_Snapshot] = []
        self._redo: list[_Snapshot] = []
        self._focus_note: int | None = None  # one-shot, like notices
        self._focus_only = False             # one-shot: focus focus_note without opening its popover
        self._edit_hinted = False            # the "turn on the sheet music" hint, once per document
        # Scan fields: see the comment at the top of "Scanning".
        self._scan_command = scan_command
        self._scan_export_command = scan_export_command
        self._scan_homr_command = scan_homr_command
        self._scan_state: dict = dict(_SCAN_IDLE)
        self._scan_thread: threading.Thread | None = None
        self._scan_proc: subprocess.Popen | None = None
        self._scan_count = 0
        self._scan_second_try = False
        # MuseScore hand-off: see the comment at the top of "Editing in MuseScore".
        self._musescore_convert_command = musescore_convert_command
        self._musescore_open_command = musescore_open_command
        self._ext_state = "idle"
        self._external: _External | None = None
        self._ext_count = 0
        self._ext_converters: set[subprocess.Popen] = set()
        self._closed = False

    # --- Reading ---

    def view(self) -> dict:
        """Everything the page shows. Pending notices are returned once, then cleared."""
        with self._lock:
            notices, self._notices = self._notices, []
            focus, self._focus_note = self._focus_note, None
            focus_only, self._focus_only = self._focus_only, False
            return {
                "app": {"version": __version__},
                "document": self._document_view(),
                "instrument": {
                    **self._cfg.to_dict(),
                    "name": self._inst.name,
                    "tuning_text": self._cfg.tuning_text(),
                    "string_count": len(self._inst.open_strings),
                },
                "presets": preset_list(),
                "score": self._score_view(),
                "pins": {str(nid): list(spot) for nid, spot in sorted(self._pins.items())},
                "notices": notices,
                "scan": dict(self._scan_state),
                "scanner": self._scanner_view(),
                "display": {"show_notation": self._settings.show_notation},
                "edits": {"count": len(self._undo), "can_undo": bool(self._undo),
                          "can_redo": bool(self._redo), "locked": self._ext_state != "idle",
                          "locked_reason": _LOCKED if self._ext_state != "idle" else None},
                "external": {
                    **self._external_status(),
                    "starting_message": _EXTERNAL_MESSAGES["starting"],
                    "program": "MuseScore",
                    "found": find_musescore(self._settings.musescore_path) is not None,
                    "path": self._settings.musescore_path,
                    "download_url": MUSESCORE_URL,
                },
                "focus_note": focus,
                "focus_only": focus_only,
            }

    def _scanner_programs(self) -> dict[str, Path | None]:
        """Where each scanning program is on this computer now (None: not found), by id."""
        return {"homr": find_homr(self._settings.homr_path),
                "audiveris": find_audiveris(self._settings.audiveris_path)}

    def _scanner_view(self) -> dict:
        """The Scanner dialog: the setting, its choices, and each program with its texts."""
        chosen = {"homr": self._settings.homr_path, "audiveris": self._settings.audiveris_path}
        programs = []
        for engine, exe in self._scanner_programs().items():
            name, path, found = ENGINE_NAMES[engine], chosen[engine], exe is not None
            label, url = _SCANNER_LINKS[engine]
            programs.append({
                "id": engine, "name": name, "found": found, "path": path,
                "status": f"{name} found" if found else f"{name} not found",
                "location": path or ("Found automatically" if found else ""),
                "about": _SCANNER_ABOUT[engine], "link_label": label, "download_url": url,
            })
        return {
            "engine": self._settings.scan_engine,
            "choices": [{"id": choice, "label": _ENGINE_LABELS[choice]} for choice in ENGINE_CHOICES],
            "programs": programs,
            "found": any(p["found"] for p in programs),
        }

    def scan_status(self) -> dict:
        """The scan state alone, ``{"state", "message", "file"}``, for polling; never consumes notices."""
        with self._lock:
            return dict(self._scan_state)

    def add_notice(self, text: str) -> None:
        """Queue a one-time message for the player; the next ``view()`` returns it (a toast)."""
        with self._lock:
            self._notices.append(text)

    def original_path(self) -> Path | None:
        """The session's copy of the scanned page the open document came from, if any."""
        with self._lock:
            return self._loaded.doc.original if self._loaded is not None else None

    def _document_view(self) -> dict | None:
        if self._loaded is None:
            return None
        doc = self._loaded.doc
        return {"name": doc.name, "kind": doc.kind, "parts": list(self._loaded.parts),
                "part": self._loaded.part, "has_original": doc.original is not None,
                "original_kind": _original_kind(doc.original), "revision": self._revision,
                "original_revision": self._loaded.opened_at if doc.original is not None else None,
                "id": self._loaded.document_id}

    def _score_view(self) -> dict | None:
        if self._loaded is None:
            return None
        loaded = self._loaded
        score = None
        # WHY scans only: a file from a notation program may leave a second voice unfinished
        # on purpose; in a scan a bar that does not add up means something was misread.
        uneven = (loaded.notation.uneven_bars
                  if loaded.notation is not None and loaded.doc.kind == "scan" else None)
        if loaded.notation is not None:
            try:
                score = build_score_view(loaded.score, loaded.solution, self._inst, self._pins,
                                         loaded.notation, uneven_bars=uneven)
            except Exception:
                # WHY: the tab must never fail because of the sheet music. Logged once per
                # document, since every command would hit it again.
                if self._notation_failed != self._revision:
                    self._notation_failed = self._revision
                    log.exception("the sheet music could not be shown; showing the tab only")
        if score is None:
            score = build_score_view(loaded.score, loaded.solution, self._inst, self._pins,
                                     uneven_bars=uneven)
        score["stats"]["solve_ms"] = loaded.solve_ms
        if score["notation"] is not None:
            # WHY: with Octave on Auto an instrument that reads plain treble an octave down
            # (guitar music) sounds the same under the treble and the treble-8 clef, unless
            # the part declares its octave with a <transpose> (every export does).
            auto_octave = (self._cfg.octave_shift is None and self._inst.written_octave_shift == -1
                           and not loaded.transposed)
            score["notation"] = {**score["notation"], "clef_hint": CLEF_HINT if auto_octave else None}
        return score

    # --- Opening ---

    def open_path(self, path: Path, display_name: str | None = None) -> dict:
        """Open a file as the current document; all-or-nothing.

        ``display_name`` (default: the file's name) is what the page shows. A scanned
        page (``SCAN_SUFFIXES``) starts a scan instead and returns at once; the
        result becomes the current document when the scan finishes.
        """
        with self._lock:
            path = Path(path)
            self._open_file(path, display_name if display_name is not None else path.name)
            return self.view()

    def open_bytes(self, name: str, data: bytes) -> dict:
        """Open uploaded file contents; ``name`` is shown but never reaches the file system."""
        with self._lock:
            suffix = Path(name).suffix.lower()
            # Only a known suffix is used in the file name, so no player text reaches the disk.
            self._check_supported(suffix, name)
            if suffix in SCAN_SUFFIXES:
                self._check_can_scan()  # refuse before writing anything
            target = self._work_dir / "upload" / f"upload{suffix}"
            try:
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(data)
            except OSError as e:
                raise _wrapped(f"Cannot open {name}: the file could not be read.") from e
            return self.open_path(target, display_name=name)

    def open_sample(self) -> dict:
        """Open the bundled sample piece."""
        return self.open_path(sample_path(), "Sample study.musicxml")

    def _check_supported(self, suffix: str, name: str) -> None:
        if suffix not in _MUSIC_SUFFIXES + (PROJECT_SUFFIX,) + SCAN_SUFFIXES:
            raise SessionError(f"Cannot open {name}: this file type is not supported.")

    def _open_file(self, path: Path, name: str) -> None:
        """Dispatch on the lower-cased suffix: project, scanned page, or MusicXML."""
        suffix = path.suffix.lower()
        self._check_supported(suffix, name)
        if suffix in SCAN_SUFFIXES:
            self._start_scan(path, name)
            return
        if suffix == PROJECT_SUFFIX:
            self._load_project(path, name)
        else:
            self._load_music(path, _Document(kind="musicxml", name=name))
        # A successful open clears an old scan error, but never hides a scan still running.
        if self._scan_state["state"] == "error":
            self._scan_state = dict(_SCAN_IDLE)

    def _load_music(self, path: Path, doc: _Document, *, project: ProjectData | None = None,
                    label: str | None = None, error: str | None = None) -> None:
        """Make the MusicXML file at ``path`` the current document.

        The file is copied to plain XML, its parts listed and part 0 read and solved
        before anything changes; any failure raises ``SessionError`` and changes nothing.
        With ``project``, its instrument, part and pins are used instead (pins through
        the stale-pin filter, or none, with a notice, when that part's tab staff was folded away)
        and the instrument becomes the session's, saved to settings.
        ``label`` (default: the document name) is what error messages call the file;
        ``error`` (default: ``"Cannot open <label>: "``) is how an error message starts,
        followed by the reason.
        """
        if error is None:
            error = f"Cannot open {label or doc.name}: "
        cfg, part = (project.instrument, project.part) if project else (self._cfg, 0)
        incoming = self._work_dir / _INCOMING
        try:
            # A plain open keeps the session's instrument, which is already built.
            inst = cfg.build() if project else self._inst
            # Only the part shown matters: another part's fold leaves this one's note ids alone.
            folded = part in to_plain_xml(path, incoming)
            parts = tuple(list_parts(incoming))
            if not parts:
                raise ValueError("the file has no parts.")
            if part >= len(parts):
                raise ValueError(f"This file has no part {part}.")
            reading, score = self._read(incoming, cfg, inst, part)
            # WHY a fold clears a project's pins: they were made when the tab staff's copies
            # counted as notes, so their ids now mean other notes.
            pins = _fitting_pins(project.pins, score, inst) if project and not folded else {}
            solution, ms = _timed_solve(score, inst, pins)
            notation = _read_notation(reading, part, score)
            os.replace(incoming, self._work_dir / _SOURCE)
        except (ValueError, OSError) as e:
            incoming.unlink(missing_ok=True)
            raise _wrapped(f"{error}{_reason(e)}") from e
        except Exception as e:
            # Defensive: the reader promises ValueError/OSError, but a file the player picked
            # must never crash the app or leave a half-open document.
            incoming.unlink(missing_ok=True)
            raise _wrapped(f"{error}the file could not be read.") from e
        self._revision += 1
        self._document_id += 1
        self._loaded = _Loaded(doc, parts, part, score, solution, ms, notation, self._revision,
                               self._document_id, reading.transposed)
        self._pins = pins
        self._clear_history()
        self._edit_hinted = False
        self._end_external("another piece was opened")
        if project:
            self._cfg, self._inst = cfg, inst
            if folded and project.pins:
                self._notices.append(_PINS_GONE)
            else:
                self._note_dropped_pins(len(project.pins) - len(pins))
            self._save_instrument()
        log.info("opened %s: %d notes, %d flags, solved in %d ms",
                 doc.name, len(score.notes), len(solution.flags), ms)

    def _load_project(self, path: Path, name: str) -> None:
        """Open the ``.tabproj`` at ``path``; all-or-nothing like every other open."""
        try:
            data = load_project(path)
        except (ValueError, OSError) as e:
            reason = str(e) if isinstance(e, ValueError) else _reason(e)
            raise _wrapped(f"Cannot open {name}: {reason}") from e
        # The embedded piece goes through the normal MusicXML path from a file of its own.
        embedded = self._work_dir / "project.musicxml"
        try:
            embedded.write_bytes(data.musicxml.encode("utf-8"))
            self._load_music(embedded, _Document(kind="project", name=data.name),
                            project=data, label=name)
        except OSError as e:
            raise _wrapped(f"Cannot open {name}: the file could not be read.") from e
        finally:
            embedded.unlink(missing_ok=True)

    def _note_dropped_pins(self, dropped: int) -> None:
        """Queue the one-time notice about pins that were removed because they no longer fit."""
        if dropped == 1:
            self._notices.append("Removed 1 pin that no longer fits.")
        elif dropped > 1:
            self._notices.append(f"Removed {dropped} pins that no longer fit.")

    # --- Scanning ---
    #
    # Which program reads a page is decided by scan.engine_order from the file type, the
    # "scan_engine" setting and the programs found; with two in the list the second is
    # the fallback when the first fails (scan.first_reading).
    #
    # Threading. A scan runs homr or Audiveris (seconds to minutes) in a daemon thread,
    # the "scan thread", started by _start_scan. Fields involved:
    #   _scan_state   {"state", "message", "file"}; written by _start_scan, by the scan
    #                 thread's progress updates and final step, and by _open_file
    #                 (error -> idle). Always replaced or edited under the lock.
    #   _scan_thread  set by _start_scan under the lock; read by wait_for_scan and close.
    #   _scan_proc    the running scanner, set by the scan thread (_scan_started) under
    #                 the lock as soon as the process exists, cleared under the lock when
    #                 the scan ends; read by close() to kill it. A scan may start up to
    #                 four processes one after the other (homr; then, if it failed,
    #                 Audiveris' ``transcribe``: the first reading, a second reading of a
    #                 page that bends, the salvage run); each replaces the last here. Between two of them it still names the
    #                 finished one, which close() kills harmlessly; the next then finds
    #                 the session closed in _scan_started and is killed there.
    #   _scan_count   numbers the scan-<n> folders; only touched by _start_scan.
    #   _scan_second_try  True while the current scan's second reading runs, so its
    #                 progress text says so; cleared by _start_scan, set under the lock by
    #                 the scan thread (and only by the scan that is still the current one).
    #   _closed       set by close() under the lock; once set, the scan thread changes
    #                 nothing (it may be killed half-way, and the work dir is going away).
    # The scan thread holds the lock only for those short updates and for its final
    # step, loading the result as the current document. It never holds it while the
    # scanner runs, so the page can keep polling scan_status() and the player can keep
    # working on the open piece: pins, instrument changes and exports all work during
    # a scan. Opening another file during a scan is allowed too; the scan keeps running
    # (state stays "running"), and when it finishes its result replaces whatever is
    # open then, exactly as if the player had opened it at that moment. A second scan
    # while one runs is refused. close() marks the session closed under the lock, then
    # (outside the lock, since the scan thread may be waiting for it) kills the
    # scanner's process tree and joins the thread before the work dir is removed.
    # Because the final step runs under the lock and does all-or-nothing loading, a
    # command never sees a half-loaded scan result.

    def _check_can_scan(self) -> None:
        """Refuse a scan after close() or while another is running; called before anything is written."""
        if self._closed:
            raise SessionError("Tab Solver is closing.")
        if self._scan_state["state"] == "running":
            raise SessionError("A scan is already running.")

    def _start_scan(self, path: Path, name: str) -> None:
        """Copy the page into the work dir and start reading it in the scan thread."""
        self._check_can_scan()
        suffix = path.suffix.lower()
        programs = self._scanner_programs()
        order = engine_order(suffix, self._settings.scan_engine,
                             [engine for engine, exe in programs.items() if exe is not None])
        if not order:
            choice = self._settings.scan_engine
            raise SessionError(_NO_SCANNER if choice == "auto"
                               else _SCANNER_MISSING.format(name=ENGINE_NAMES[choice]))
        n = self._scan_count + 1
        folder = self._work_dir / f"scan-{n}"
        # Both programs decide what a file is by its extension, so the copy keeps it; only
        # a known suffix reaches the disk, never the player's file name.
        src = folder / f"input{suffix}"
        out_dir = folder / "out"
        # WHY a second copy: homr writes its result (and a picture or two) next to its
        # input, so its input gets a folder of its own, which is then homr's output folder.
        homr_src = folder / "homr" / src.name
        try:
            shutil.rmtree(folder, ignore_errors=True)  # a leftover from a reused work_dir
            folder.mkdir(parents=True)
            shutil.copyfile(path, src)
            if "homr" in order:
                homr_src.parent.mkdir()
                shutil.copyfile(src, homr_src)
        except OSError as e:
            shutil.rmtree(folder, ignore_errors=True)
            raise _wrapped(f"Cannot open {name}: {_reason(e)}") from e

        def on_output(line: str) -> None:
            # Bound to scan n: a late line from an older scan must not overwrite this one's text.
            with self._lock:
                if self._scan_count == n:
                    self._scan_output(line)

        def on_retry() -> None:
            with self._lock:
                if self._scan_count == n and not self._closed and self._scan_state["state"] == "running":
                    self._scan_second_try = True
                    self._scan_state = {**self._scan_state, "message": _SECOND_TRY + _SCAN_START}

        def on_fallback(failed: str, following: str) -> None:
            with self._lock:
                if self._scan_count == n and not self._closed and self._scan_state["state"] == "running":
                    self._scan_second_try = False  # the other program starts from its first reading
                    message = _FALLBACK.format(failed=ENGINE_NAMES[failed], following=ENGINE_NAMES[following])
                    self._scan_state = {**self._scan_state, "message": message}

        previous = (self._scan_count, self._scan_state, self._scan_thread)
        try:
            # Built now, not in the thread, so the commands reflect the moment of the request.
            attempts = [
                self._homr_attempt(programs[engine], homr_src, on_output) if engine == "homr"
                else self._audiveris_attempt(programs[engine], src, out_dir, on_output, on_retry)
                for engine in order]
            self._scan_count = n
            self._scan_second_try = False
            self._scan_state = {"state": "running", "message": _SCAN_START, "file": name}
            self._scan_thread = threading.Thread(
                target=self._scan_worker, args=(attempts, src, name, on_fallback),
                name=f"scan-{n}", daemon=True)
            self._scan_thread.start()
        except Exception as e:
            # Never leave the state stuck at "running" with no thread to finish it.
            self._scan_count, self._scan_state, self._scan_thread = previous
            shutil.rmtree(folder, ignore_errors=True)
            reason = (e.strerror if isinstance(e, OSError) else None) or str(e) or type(e).__name__
            raise _wrapped(f"The scanner could not be started: {reason}") from e
        log.info("scan started: %s", name)

    def _audiveris_attempt(self, exe: Path, src: Path, out_dir: Path, on_output: Callable[[str], None],
                           on_retry: Callable[[], None]) -> Attempt:
        """Audiveris' go at ``src`` (``scan.transcribe``), with its commands built now."""
        command = list(self._scan_command(exe, src, out_dir))
        build, build_export = self._scan_command, self._scan_export_command

        def export_command(book: Path, sheets: Sequence[int]) -> list[str]:
            return list(build_export(exe, book, out_dir, sheets))

        def retry_command(folder: Path, sheets: Sequence[int]) -> list[str]:
            return list(build(exe, src, folder, curved=True, sheets=tuple(sheets)))

        def run() -> ScanResult:
            return transcribe(command, export_command, out_dir, retry_command=retry_command,
                              on_output=on_output, on_start=self._scan_started, on_retry=on_retry)

        return Attempt("audiveris", run)

    def _homr_attempt(self, exe: Path, src: Path, on_output: Callable[[str], None]) -> Attempt:
        """homr's go at ``src``, which lies alone in the folder homr will write to."""
        command = list(self._scan_homr_command(exe, src))

        def run() -> ScanResult:
            return transcribe_homr(command, src.parent, on_output=on_output, on_start=self._scan_started)

        return Attempt("homr", run)

    def _scan_worker(self, attempts: Sequence[Attempt], src: Path, name: str,
                     on_fallback: Callable[[str, str], None]) -> None:
        """The scan thread: run the scanner(s) without the lock, then load the result under it."""
        try:
            # Read without the lock: a plain attribute, and close() sets it before it kills.
            result = first_reading(attempts, on_fallback, stopped=lambda: self._closed)
            files = result.files
        except Exception as e:
            with self._lock:
                self._scan_proc = None
                if self._closed:
                    return
                if isinstance(e, ScanError):
                    message = str(e)
                else:  # defensive: the thread must never die leaving the state "running"
                    message = _SCAN_CRASHED
                log.exception("scan of %s failed", name)
                self._scan_state = {"state": "error", "message": message, "file": name}
            return
        with self._lock:
            self._scan_proc = None
            if self._closed:
                return
            try:
                self._load_music(files[0], _Document(kind="scan", name=name, original=src),
                                 error="The scanner's result could not be read: ")
            except SessionError as e:  # already logged with its traceback by _load_music
                self._scan_state = {"state": "error", "message": str(e), "file": name}
                return
            except Exception:  # defensive, as above: never leave the state "running"
                log.exception("loading the scan of %s failed", name)
                self._scan_state = {"state": "error", "message": _SCAN_CRASHED, "file": name}
                return
            self._notices.extend(_scan_notices(result))
            self._scan_state = dict(_SCAN_IDLE)
            log.info("scan finished: %s", name)

    def _scan_started(self, proc: subprocess.Popen) -> None:
        """Remember the running scanner so close() can stop it; stop it now if already closed."""
        with self._lock:
            if not self._closed:
                self._scan_proc = proc
                return
        kill_tree(proc)

    def _scan_output(self, line: str) -> None:
        """One scanner output line: show progress text for the lines that have some."""
        message = progress_message(line)
        if message is None:
            return
        with self._lock:
            if not self._closed and self._scan_state["state"] == "running":
                if self._scan_second_try:
                    message = _SECOND_TRY + message
                self._scan_state = {**self._scan_state, "message": message}

    def wait_for_scan(self, timeout: float | None = None) -> None:
        """Wait until the current scan (if any) has finished; used by tests (the app itself polls)."""
        with self._lock:
            thread = self._scan_thread
        # Joined outside the lock: the scan thread needs the lock to finish.
        if thread is not None:
            thread.join(timeout)

    def set_scanner_path(self, engine: str, path: str) -> dict:
        """Use the scanning program ``engine`` ("homr" or "audiveris") at ``path``
        (``""`` = find it automatically); saved to settings."""
        with self._lock:
            if not isinstance(engine, str) or engine not in ENGINE_NAMES:
                raise SessionError("That scanner is not known.")
            if not isinstance(path, str) or (path and not Path(path).is_file()):
                raise SessionError("That file does not exist.")
            setattr(self._settings, f"{engine}_path", path)
            self._save_settings()
            log.info("%s location %s", ENGINE_NAMES[engine], "set" if path else "cleared")
            return self.view()

    def set_audiveris_path(self, path: str) -> dict:
        """Use the Audiveris program at ``path`` (``""`` = find it automatically); saved to settings."""
        return self.set_scanner_path("audiveris", path)

    def set_homr_path(self, path: str) -> dict:
        """Use the homr program at ``path`` (``""`` = find it automatically); saved to settings."""
        return self.set_scanner_path("homr", path)

    def set_scan_engine(self, choice: object) -> dict:
        """Choose which program reads pages: one of ``scan.ENGINE_CHOICES``; saved to settings.

        A scan that is already running is not affected.
        """
        with self._lock:
            if not isinstance(choice, str) or choice not in ENGINE_CHOICES:
                raise SessionError("That scanner setting is not valid.")
            self._settings.scan_engine = choice
            self._save_settings()
            log.info("scanner setting: %s", choice)
            return self.view()

    # --- Display ---

    def set_display(self, data: Mapping[str, object]) -> dict:
        """Change how the piece is shown: ``{"show_notation": true|false}``; saved to settings.

        Works with or without an open document; nothing is re-read or re-solved.
        """
        with self._lock:
            # type() rather than isinstance(): 1 and 0 are not a switch position.
            if (not isinstance(data, Mapping) or set(data) != {"show_notation"}
                    or type(data["show_notation"]) is not bool):
                raise SessionError("That display setting is not valid.")
            self._settings.show_notation = data["show_notation"]
            self._save_settings()
            log.info("sheet music %s", "shown" if data["show_notation"] else "hidden")
            return self.view()

    # --- Instrument ---

    def set_instrument(self, data: Mapping[str, object]) -> dict:
        """Change instrument fields and/or the part; missing fields keep their value.

        Re-reads and re-solves the open document, drops pins that no longer fit (all of
        them when the part changes), and saves the accepted instrument in the settings.
        """
        with self._lock:
            cfg = self._merged_config(data)
            try:
                inst = cfg.build()
            except ValueError as e:
                raise _wrapped(str(e)) from e
            part = self._requested_part(data)

            loaded, pins = self._loaded, dict(self._pins)
            if self._loaded is not None:
                reading, score = self._reread(cfg, inst, part)
                if part != self._loaded.part:
                    pins = {}  # note ids belong to a part, so no pin carries over
                else:
                    pins = _fitting_pins(self._pins, score, inst)
                solution, ms = _timed_solve(score, inst, pins)
                notation = self._loaded.notation
                if part != self._loaded.part:
                    notation = _read_notation(reading, part, score)
                loaded = dataclasses.replace(self._loaded, part=part, score=score,
                                             solution=solution, solve_ms=ms, notation=notation,
                                             transposed=reading.transposed)
            dropped = len(self._pins) - len(pins)

            if self._loaded is not None and part != self._loaded.part:
                self._clear_history()  # the pins kept for undo belong to the old part's notes
                # A load would bring back the old part's view of the piece; end it instead.
                self._end_external("the part changed")
                # WHY: every note id now means a note of the other part, so a command made
                # for the old part (another window, the bridge) must be refused as stale,
                # and the page must close its popover, as for another document.
                self._revision += 1
                self._document_id += 1
                loaded = dataclasses.replace(loaded, document_id=self._document_id)
            self._cfg, self._inst, self._loaded, self._pins = cfg, inst, loaded, pins
            self._note_dropped_pins(dropped)
            self._save_instrument()
            log.info("instrument changed")
            return self.view()

    def _merged_config(self, data: Mapping[str, object]) -> InstrumentConfig:
        """The current config with ``data`` applied, validated; SessionError if invalid."""
        current = self._cfg
        values = current.to_dict()
        if "preset" in data:
            preset = data["preset"]
            if isinstance(preset, str) and preset != current.preset and preset in PRESETS:
                # A new preset brings its own neck and reach; explicit values in data still win.
                fresh = InstrumentConfig.from_preset(preset)
                values.update(frets=fresh.frets, open_reach=fresh.open_reach,
                              barre_reach=fresh.barre_reach)
            if preset is None and "tuning" not in data:
                # Switching to custom starts from the instrument on screen.
                values["tuning"] = current.tuning_text()
        values.update({k: v for k, v in data.items() if k in _CONFIG_FIELDS})
        try:
            return InstrumentConfig.from_dict(values)
        except ValueError as e:
            raise _wrapped(str(e)) from e

    def _requested_part(self, data: Mapping[str, object]) -> int:
        """The part ``data`` asks for (default: the current one); SessionError if it does not exist."""
        current = self._loaded.part if self._loaded is not None else 0
        if "part" not in data:
            return current
        part = data["part"]
        parts = self._loaded.parts if self._loaded is not None else ()
        # type() rather than isinstance(): True is not part 1.
        if type(part) is int and (part == current or 0 <= part < len(parts)):
            return part
        raise SessionError(f"This file has no part {part}.")

    def _save_instrument(self) -> None:
        """Remember the instrument for the next run; a failed save does not undo the change."""
        self._settings.instrument = self._cfg.to_dict()
        self._save_settings()

    def _save_settings(self) -> None:
        """Write the settings; a failed save is logged and does not undo the change."""
        try:
            self._settings.save()
        except OSError:
            log.exception("could not save settings")

    # --- Pins ---

    def _check_revision(self, revision: object) -> None:
        """Refuse a command the page made for another version of the music (``revision`` is
        the ``document.revision`` it last drew; None: no check, for tests and the bridge).

        WHY: a scan result, a MuseScore load or a correction from another window may have
        replaced the music since; a note id from the old view would land on another note.
        """
        if revision is None or self._loaded is None:
            return
        if type(revision) is not int or revision != self._revision:
            raise StaleError(_STALE)

    def pin(self, note_id: int, string: int, fret: int, *, revision: int | None = None) -> dict:
        """Force a note onto ``(string, fret)`` and re-solve."""
        with self._lock:
            _check_pin_input(note_id, string, fret)
            if self._loaded is None:
                raise SessionError("Open a piece first.")
            self._check_revision(revision)
            try:
                note = self._loaded.score.by_id(note_id)
            except KeyError:
                raise SessionError("That note is not in this piece.") from None
            if (string, fret) not in self._inst.positions(note.pitch):
                raise SessionError(f"That note cannot be played on string {string}, fret {fret}.")
            self._resolve({**self._pins, note_id: (string, fret)})
            log.info("pinned note %d", note_id)
            return self.view()

    def unpin(self, note_id: int, *, revision: int | None = None) -> dict:
        """Let the solver choose for this note again; unpinning an unpinned note is a no-op."""
        with self._lock:
            _check_pin_input(note_id)
            self._check_revision(revision)
            if self._loaded is not None and note_id in self._pins:
                self._resolve({k: v for k, v in self._pins.items() if k != note_id})
                log.info("unpinned note %d", note_id)
            return self.view()

    def clear_pins(self, *, revision: int | None = None) -> dict:
        """Remove every pin and re-solve."""
        with self._lock:
            self._check_revision(revision)
            if self._loaded is not None and self._pins:
                self._resolve({})
                log.info("cleared pins")
            return self.view()

    def _resolve(self, pins: Pins) -> None:
        """Solve the open score with ``pins`` (already checked), then store both."""
        solution, ms = _timed_solve(self._loaded.score, self._inst, pins)
        self._loaded = dataclasses.replace(self._loaded, solution=solution, solve_ms=ms)
        self._pins = pins

    # --- Corrections ---
    #
    # A correction edits the session's copy of the file (source.musicxml) with
    # tabsolver.musicxml_edit, all-or-nothing: the edited file is written to
    # incoming.musicxml, read, its pins carried over through the edit's id map and
    # solved; only then does it replace source.musicxml. The state before it (file text
    # and pins) goes on the undo stack. Undo and redo swap such snapshots the same way.

    def edit(self, data: Mapping[str, object], *, revision: int | None = None) -> dict:
        """Make one correction (``{"op": ...}``, see ``tabapp.corrections``) and re-solve.

        A correction that would change nothing returns the view as it is, with no history
        entry. ``revision``: see ``_check_revision``.
        """
        with self._lock:
            if self._loaded is None:
                raise SessionError("Open a piece first.")
            self._check_revision(revision)
            self._check_unlocked()
            try:
                correction = parse_correction(data)
            except ValueError:
                raise SessionError(INVALID) from None
            if self._loaded.notation is None:
                raise SessionError("This piece cannot be corrected here.")
            if correction.note_id is not None and not _has_note(self._loaded.score, correction.note_id):
                raise SessionError("That note is not in this piece.")
            source, incoming = self._work_dir / _SOURCE, self._work_dir / _INCOMING
            try:
                result = correction.apply(source, incoming, self._loaded.part)
            except ValueError as e:
                # The edit's refusals are sentences for the player ("That chord already has
                # this note."), not failures: no traceback.
                incoming.unlink(missing_ok=True)
                raise SessionError(str(e)) from None
            except OSError as e:
                incoming.unlink(missing_ok=True)
                raise _wrapped(f"That correction could not be made: {_reason(e)}") from e
            except Exception as e:
                # Defensive, as in _load_music: a bug in the edit must never break the session.
                incoming.unlink(missing_ok=True)
                raise _wrapped("That correction could not be made.") from e
            if not result.changed:
                incoming.unlink(missing_ok=True)
                # Nothing to do (the accidental the note already prints, say): the page keeps
                # the note selected, no history entry, the revision stays.
                self._focus_note = correction.focus(result) if correction.focus_on == "same" else None
                return self.view()
            try:
                # The reader's own normal form, as when opening. WHY: an edit can make a tab
                # staff a plain copy of the notes; the reader then folds it and every id in
                # ``result`` means another note. (Safe in place: the file is parsed whole
                # before it is written.)
                folded = self._loaded.part in to_plain_xml(incoming, incoming)
            except (ValueError, OSError) as e:
                incoming.unlink(missing_ok=True)
                raise _wrapped(f"{_CORRECTION_FAILED}{_reason(e)}") from e
            except Exception as e:
                incoming.unlink(missing_ok=True)
                raise _wrapped("That correction could not be made.") from e
            # A deleted note's pin goes quietly. When two notes become one (two tie chains
            # joined), the pin of the lower old id wins. After a fold no old id can be trusted.
            pins: Pins = {}
            for nid in () if folded else sorted(self._pins):
                new_id = result.id_map.get(nid)
                if new_id is not None and new_id not in pins:
                    pins[new_id] = self._pins[nid]
            had_pins = bool(self._pins)
            old_score = self._loaded.score
            self._swap_in(incoming, pins, self._undo, clear_redo=True)
            if folded:
                self._focus_note, self._focus_only = None, False
                self._notices.append(_TAB_FOLDED + (_TAB_FOLDED_PINS if had_pins else ""))
            elif correction.focus_on == "neighbour":
                self._focus_note = _neighbour(old_score, correction.note_id, self._loaded.score)
                self._focus_only = self._focus_note is not None
            else:
                self._focus_note = correction.focus(result)
            if result.replaced_key_changes:
                self._notices.append(_KEY_CHANGES_GONE)
            if result.replaced_clef_changes:
                self._notices.append(_CLEF_CHANGES_GONE)
            if not self._settings.show_notation and not self._edit_hinted:
                self._edit_hinted = True
                self._notices.append(_EDIT_HINT)
            log.info("corrected: %s", correction.description)
            return self.view()

    def undo(self, *, revision: int | None = None) -> dict:
        """Go back to the piece before the last correction; with nothing to undo, the view as it is."""
        with self._lock:
            self._check_revision(revision)
            self._check_unlocked()
            if self._loaded is not None and self._undo:
                self._restore(self._undo, self._redo)
                log.info("undid a correction")
            return self.view()

    def redo(self, *, revision: int | None = None) -> dict:
        """Make the last undone correction again; with nothing to redo, the view as it is."""
        with self._lock:
            self._check_revision(revision)
            self._check_unlocked()
            if self._loaded is not None and self._redo:
                self._restore(self._redo, self._undo)
                log.info("redid a correction")
            return self.view()

    def _check_unlocked(self) -> None:
        """Refuse a correction, undo or redo while MuseScore has the piece (DECISIONS M10).

        WHY: a load replaces the whole piece with what MuseScore saved, which was made from
        the piece as it was when the hand-off started; a correction made here meanwhile
        would be silently lost.
        """
        if self._ext_state != "idle":
            raise SessionError(_LOCKED)

    def _restore(self, take: list[_Snapshot], give: list[_Snapshot]) -> None:
        """Bring back the snapshot on top of ``take``; the current state goes onto ``give``."""
        incoming = self._work_dir / _INCOMING
        try:
            incoming.write_bytes(take[-1].source)
        except OSError as e:
            incoming.unlink(missing_ok=True)
            raise _wrapped(f"That correction could not be undone: {_reason(e)}") from e
        self._swap_in(incoming, take[-1].pins, give, clear_redo=False, part=take[-1].part)
        take.pop()

    def _swap_in(self, incoming: Path, pins: Pins, history: list[_Snapshot], *, clear_redo: bool,
                 error: str = _CORRECTION_FAILED, part: int | None = None,
                 first_part_fallback: bool = False) -> bool:
        """Make ``incoming`` the open piece with ``pins`` (through the stale-pin filter); the
        state it replaces goes onto ``history``. All-or-nothing: on failure nothing changes
        and the SessionError's message is ``error`` followed by the reason.

        ``part`` (default: the current one) is the part to show. When the file has fewer
        parts, ``first_part_fallback`` shows part 1 instead of refusing; returns True then.
        """
        loaded = self._loaded
        part = loaded.part if part is None else part
        source = self._work_dir / _SOURCE
        fell_back = False
        try:
            before = _Snapshot(source.read_bytes(), dict(self._pins), loaded.part)
            # Listed again because a piece from MuseScore (or an undo past one) may have other
            # parts; a correction never changes them.
            parts = tuple(list_parts(incoming))
            if part >= len(parts):
                if not (first_part_fallback and parts):
                    raise ValueError(f"This file has no part {part + 1}.")
                part, fell_back = 0, True
            reading, score = self._read(incoming, self._cfg, self._inst, part)
            kept = _fitting_pins(pins, score, self._inst)
            solution, ms = _timed_solve(score, self._inst, kept)
            notation = _read_notation(reading, part, score)
            os.replace(incoming, source)
        except Exception as e:
            # Defensive: the edit wrote a file the reader should always accept.
            incoming.unlink(missing_ok=True)
            reason = _reason(e) if isinstance(e, (ValueError, OSError)) else "the file could not be read."
            raise _wrapped(f"{error}{reason}") from e
        history.append(before)
        del history[:-_MAX_UNDO]
        if clear_redo:
            self._redo.clear()
        self._loaded = dataclasses.replace(loaded, parts=parts, part=part, score=score, solution=solution,
                                           solve_ms=ms, notation=notation, transposed=reading.transposed)
        self._pins = kept
        self._revision += 1
        self._focus_note, self._focus_only = None, False
        self._note_dropped_pins(len(pins) - len(kept))
        return fell_back

    def _clear_history(self) -> None:
        self._undo.clear()
        self._redo.clear()

    # --- Editing in MuseScore ---
    #
    # The hand-off. start_external_edit converts the open piece (a snapshot of
    # source.musicxml) to a native work_dir/musescore-<n>/"Tab Solver edit.mscz" and opens
    # MuseScore's window on it, so the player only ever presses Ctrl+S there. A save is
    # noticed by the file's modification time. load_external_edit converts the .mscz back
    # (back-<k>.musicxml) and loads it exactly like a correction (_swap_in: one undo entry,
    # redo cleared), without pins, since note ids cannot be matched across an outside edit.
    # The hand-off stays open after a load; end_external_edit, opening another piece, a
    # part change or close() end it (with a notice when a save was not loaded). While it
    # is not idle, edit/undo/redo are refused (_check_unlocked), because a load replaces
    # the whole piece with what MuseScore saved. Fields:
    #   _ext_state       "idle" -> "starting" -> "open" -> "idle"; written under the lock.
    #   _external        the _External of the hand-off ("starting" or "open"), else None.
    #   _ext_count       numbers the musescore-<n> folders.
    #   _ext_converters  headless conversions running now, so close() can stop them.
    # Threading. A conversion takes 5-7 s, so it runs in the CALLING thread (an HTTP or
    # bridge worker) with the lock released: the state says "starting" meanwhile (the page
    # polls external_status()), every other command keeps working, and the caller gets
    # the result or the error directly. (Simpler than a background thread, whose error
    # would have to be stored until the page fetched it.) When the conversion is done the
    # lock is taken again and the result is used only if the same _External is still
    # current (`is`): ending the hand-off, opening another piece or close() in between
    # make it moot. A load in progress is marked on the _External (`loading`), so a second
    # load is refused. close() kills running conversions (headless processes of ours) but
    # never MuseScore's window: the player may have other scores open in it, and closing
    # it is the player's business.

    def start_external_edit(self) -> dict:
        """Open the current music in MuseScore's window, as a ``.mscz`` it saves in place.

        Returns the view with ``external.state`` "open", or the view unchanged when a
        hand-off is already starting or open. Takes seconds (the conversion), without
        holding the lock. SessionError without a document, without MuseScore, or when
        converting or starting it fails; the state is then "idle" again.
        """
        with self._lock:
            self._check_open()
            if self._loaded is None:
                raise SessionError("Open a piece first.")
            if self._ext_state != "idle":
                return self.view()
            exe = find_musescore(self._settings.musescore_path)
            if exe is None:
                raise SessionError(_NO_MUSESCORE)
            self._ext_count += 1
            folder = self._work_dir / f"musescore-{self._ext_count}"
            ext = _External(mscz=folder / _EDIT_FILE)
            # A copy, because a correction made while MuseScore converts replaces source.musicxml.
            snapshot = folder / "start.musicxml"
            try:
                shutil.rmtree(folder, ignore_errors=True)  # a leftover from a reused work_dir
                folder.mkdir(parents=True)
                strip_tab(self._work_dir / _SOURCE, snapshot)
                convert = list(self._musescore_convert_command(exe, snapshot, ext.mscz))
                window = list(self._musescore_open_command(exe, ext.mscz))
            except (OSError, ValueError) as e:
                raise _wrapped("The piece could not be prepared for MuseScore.") from e
            self._ext_state, self._external = "starting", ext
        try:
            self._external_convert(convert, ext.mscz)
        except BaseException as e:
            # Whatever went wrong, the state must not stay "starting": the page would poll
            # for ever and Edit in MuseScore would do nothing.
            with self._lock:
                if self._external is ext:
                    self._ext_state, self._external = "idle", None
            if isinstance(e, MuseScoreError):
                raise _wrapped(str(e)) from e
            if isinstance(e, Exception):
                raise _wrapped(_NOT_OPENED) from e
            raise
        with self._lock:
            self._check_open()
            if self._external is not ext:  # ended while converting: nothing to open
                return self.view()
            try:
                ext.seen = _mtime(ext.mscz)
                ext.pid = musescore.launch(window)
            except Exception as e:
                self._ext_state, self._external = "idle", None
                raise _wrapped(str(e) if isinstance(e, MuseScoreError) else _NOT_OPENED) from e
            self._ext_state = "open"
            # The process id is logged so a maintainer can tell which MuseScore the app started.
            log.info("MuseScore opened on the piece (process %d)", ext.pid)
            return self.view()

    def external_status(self) -> dict:
        """The hand-off alone, ``{"state", "changed", "message", "done_label"}``, for polling;
        never consumes notices."""
        with self._lock:
            return self._external_status()

    def _external_status(self) -> dict:
        state = self._ext_state
        changed = state == "open" and self._external_changed()
        return {"state": state, "changed": changed, "message": _EXTERNAL_MESSAGES[state],
                "done_label": "Done without loading" if changed else "Done"}

    def _external_changed(self) -> bool:
        """True when the ``.mscz`` was saved since it was written or last loaded."""
        # Any change of the time counts, not only a later one: a clock set back must not
        # hide a save.
        now = _mtime(self._external.mscz)
        return now is not None and now != self._external.seen

    def load_external_edit(self, *, revision: int | None = None) -> dict:
        """Load what was saved in MuseScore as the current music; one entry in the undo history.

        Pins are cleared (with a notice). All-or-nothing; takes seconds (the conversion),
        without holding the lock. SessionError when nothing is being edited, nothing was
        saved since the last load, or the result cannot be converted or read.
        ``revision``: see ``_check_revision``.
        """
        with self._lock:
            self._check_open()
            self._check_revision(revision)
            ext = self._external
            if self._ext_state != "open" or ext is None or self._loaded is None:
                raise SessionError(_NOT_EDITING)
            if ext.loading:
                raise SessionError("Your changes are already being loaded.")
            seen = _mtime(ext.mscz)
            if seen is None or seen == ext.seen:
                raise SessionError(_NO_CHANGES)
            exe = find_musescore(self._settings.musescore_path)
            if exe is None:
                raise SessionError(_NO_MUSESCORE)
            ext.loads += 1
            back = ext.mscz.with_name(f"back-{ext.loads}.musicxml")
            command = list(self._musescore_convert_command(exe, ext.mscz, back))
            ext.loading = True
        try:
            try:
                self._external_convert(command, back)
            except MuseScoreError as e:
                raise _wrapped(str(e)) from e
            with self._lock:
                self._check_open()
                if self._external is not ext:
                    raise SessionError(_NOT_EDITING)
                self._load_external_result(back)
                # The time read before converting: a save made meanwhile is noticed next.
                ext.seen = seen
                log.info("loaded changes from MuseScore (load %d)", ext.loads)
                return self.view()
        finally:
            with self._lock:
                ext.loading = False

    def _load_external_result(self, back: Path) -> None:
        """Make MuseScore's converted file the open piece, like a correction; under the lock."""
        incoming = self._work_dir / _INCOMING
        try:
            to_plain_xml(back, incoming)  # the reader's own normal form, as when opening
        except Exception as e:
            incoming.unlink(missing_ok=True)
            reason = _reason(e) if isinstance(e, (ValueError, OSError)) else "the file could not be read."
            raise _wrapped(f"{_FROM_MUSESCORE}{reason}") from e
        had_pins = bool(self._pins)
        fell_back = self._swap_in(incoming, {}, self._undo, clear_redo=True, error=_FROM_MUSESCORE,
                                  first_part_fallback=True)
        self._notices.append(_LOADED + (_PINS_CLEARED if had_pins else ""))
        if fell_back:
            self._notices.append(_FEWER_PARTS)

    def end_external_edit(self) -> dict:
        """End the hand-off: the app forgets the file. MuseScore itself is left alone."""
        with self._lock:
            self._end_external("done")
            return self.view()

    def _end_external(self, why: str, *, notify: bool = True) -> None:
        """End the hand-off, if any. With ``notify``, a save not yet loaded is not lost silently."""
        if self._ext_state == "idle":
            return
        if notify and self._ext_state == "open" and self._external_changed():
            self._notices.append(_NOT_LOADED)
        self._ext_state, self._external = "idle", None
        log.info("MuseScore hand-off ended (%s)", why)

    def _external_convert(self, command: list[str], dst: Path) -> None:
        """Run one MuseScore conversion; call it WITHOUT the lock. close() can stop it meanwhile."""
        def started(proc: subprocess.Popen) -> None:
            with self._lock:
                if not self._closed:
                    self._ext_converters.add(proc)
                    return
            kill_tree(proc)

        try:
            musescore.convert(command, dst, on_start=started)
        finally:
            with self._lock:
                self._ext_converters = {p for p in self._ext_converters if p.poll() is None}

    def set_musescore_path(self, path: str) -> dict:
        """Use the MuseScore program at ``path`` (``""`` = find it automatically); saved to settings."""
        with self._lock:
            if not isinstance(path, str) or (path and not Path(path).is_file()):
                raise SessionError("That file does not exist.")
            self._settings.musescore_path = path
            self._save_settings()
            log.info("MuseScore location %s", "set" if path else "cleared")
            return self.view()

    def _check_open(self) -> None:
        """Refuse a command that starts something after close()."""
        if self._closed:
            raise SessionError("Tab Solver is closing.")

    # --- Exporting ---

    def export(self, fmt: str) -> tuple[str, bytes]:
        """The open document as ``fmt`` (one of ``EXPORT_FORMATS``): (suggested file name, content)."""
        with self._lock:
            name, content = self._build_export(fmt)
            log.info("exported %s as %s", fmt, name)
            return name, content

    def export_to(self, fmt: str, dst: Path) -> None:
        """Write ``export(fmt)`` to ``dst``; creates no folders, so a missing one is an error."""
        with self._lock:
            dst = Path(dst)
            _, content = self._build_export(fmt)
            try:
                dst.write_bytes(content)
            except OSError as e:
                raise _wrapped(f"Could not save {dst.name}: {e.strerror or e}") from e
            log.info("exported %s to %s", fmt, dst.name)

    def _build_export(self, fmt: str) -> tuple[str, bytes]:
        """Build an export without logging it (both public methods log their own line)."""
        if self._loaded is None:
            raise SessionError("Open a piece first.")
        if fmt not in EXPORT_FORMATS:
            raise SessionError(f"Unknown export format: {fmt}")
        loaded = self._loaded
        # Only the last suffix goes: "piece.tab.musicxml" -> "piece.tab".
        stem = Path(loaded.doc.name).stem or "untitled"
        source = self._work_dir / _SOURCE
        try:
            if fmt == "musicxml":
                tmp = self._work_dir / "export.musicxml"
                try:
                    write_tab(source, tmp, loaded.solution, self._inst, part=loaded.part,
                              octave_shift=self._cfg.octave_shift)
                    return f"{stem}.tab.musicxml", tmp.read_bytes()
                finally:
                    tmp.unlink(missing_ok=True)
            if fmt == "text":
                return f"{stem}.tab.txt", self._text_export(loaded).encode("utf-8")
            data = ProjectData(loaded.doc.name, source.read_bytes().decode("utf-8"),
                               self._cfg, loaded.part, dict(self._pins))
            return f"{stem}{PROJECT_SUFFIX}", project_bytes(data)
        except (OSError, ValueError) as e:
            raise _wrapped(f"Could not export {loaded.doc.name}: {_reason(e)}") from e

    def _text_export(self, loaded: _Loaded) -> str:
        """Name, instrument, ASCII tab and flags as plain text, ending in one newline."""
        header = f"{self._inst.name}: {self._cfg.tuning_text()}"
        if self._cfg.capo != 0:
            header += f", capo {self._cfg.capo}"
        tab = ascii_tab(loaded.score, loaded.solution, self._inst).rstrip("\n")
        flags = format_flags(loaded.solution.flags)
        return "\n".join([loaded.doc.name, header, "", tab, "", flags]) + "\n"

    # --- Shared helpers ---

    def _read(self, source: Path, cfg: InstrumentConfig, inst: Instrument,
              part: int) -> tuple[PartReading, Score]:
        """Read ``part`` of ``source`` the way ``cfg``/``inst`` say; errors go to the caller.

        The ``PartReading`` is returned too, so the sheet music can come from the same walk.
        """
        reading = read_part(source, part=part)
        return reading, reading.score(octave_shift=cfg.octave_shift,
                                      default_octave_shift=inst.written_octave_shift)

    def _reread(self, cfg: InstrumentConfig, inst: Instrument, part: int) -> tuple[PartReading, Score]:
        """Read ``part`` of the open document again; any failure is a SessionError naming the part."""
        # The player sees parts numbered from 1; the index is 0-based.
        message = f"Cannot read part {part + 1} of {self._loaded.doc.name}"
        try:
            return self._read(self._work_dir / _SOURCE, cfg, inst, part)
        except (ValueError, OSError) as e:
            raise _wrapped(f"{message}: {_reason(e)}") from e
        except Exception as e:  # defensive, as in _load_music
            raise _wrapped(f"{message}: the file could not be read.") from e

    def close(self) -> None:
        """Stop a running scan and MuseScore conversions, then remove the work folder. Safe to call twice.

        A MuseScore window the app opened is left running (see "Editing in MuseScore").
        """
        with self._lock:
            self._closed = True
            thread, proc = self._scan_thread, self._scan_proc
            converters = list(self._ext_converters)
            self._end_external("Tab Solver is closing", notify=False)
        # Outside the lock: the scan thread may be waiting for it and must be able to finish.
        for converter in converters:
            kill_tree(converter)
        if proc is not None:
            kill_tree(proc)
        if thread is not None:
            thread.join(timeout=30)
            if thread.is_alive():
                log.warning("the scan thread did not stop")
        with self._lock:
            shutil.rmtree(self._work_dir, ignore_errors=True)


def _scan_notices(result: ScanResult) -> list[str]:
    """The notices a finished scan adds, in the order the player should read them."""
    notices = []
    if result.fallback_from is not None:
        notices.append(f"{ENGINE_NAMES[result.fallback_from]} could not read this page, "
                       f"so {ENGINE_NAMES[result.engine]} read it instead.")
    if len(result.files) > 1:
        notices.append(f"The scan contains {len(result.files)} movements. Showing the first.")
    skipped = len(result.skipped_sheets)
    if skipped == 1:
        notices.append("1 page had no readable music and was skipped.")
    elif skipped > 1:
        notices.append(f"{skipped} pages had no readable music and were skipped.")
    interline = result.report.interline
    if interline is not None and interline < _SMALL_INTERLINE:
        notices.append(f"This picture is small: its staff lines are about {interline} pixels apart, and the "
                       "scanner works best at 20 or more. Expect mistakes. Scan at 300 dpi, or photograph "
                       "the page flat and closer.")
    clefless = result.report.clefless_staves
    if clefless > 0:
        staves = "1 staff" if clefless == 1 else f"{clefless} staves"
        notices.append(f"The scanner could not read the clef on {staves}, so some notes may be wrong.")
    lost = [str(n) for n in result.report.lost_measures]
    if len(lost) == 1:
        notices.append(f"The scanner could not write out bar {lost[0]}, so it is missing here.")
    elif lost:
        notices.append(f"The scanner could not write out bars {', '.join(lost[:-1])} and {lost[-1]}, "
                       "so they are missing here.")
    return notices


def _initial_instrument(saved: dict | None) -> tuple[InstrumentConfig, Instrument]:
    """The saved instrument when it still builds, else the default one."""
    if saved is not None:
        try:
            cfg = InstrumentConfig.from_dict(saved)
            return cfg, cfg.build()
        except ValueError:
            log.warning("saved instrument %r is unusable; using the default", saved)
    cfg = InstrumentConfig()
    return cfg, cfg.build()


# Scanned-page types the WebView (Chromium) cannot draw in an <img>.
_UNPREVIEWABLE = (".tif", ".tiff")


def _original_kind(original: Path | None) -> str | None:
    """How the page shows the scanned page: "pdf" (in a frame), "image", "unsupported"
    (a sentence instead of a broken image), or None without one."""
    if original is None:
        return None
    suffix = original.suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    return "unsupported" if suffix in _UNPREVIEWABLE else "image"


def _check_pin_input(*values: object) -> None:
    """Pin arguments must be real ints: True == 1 and 1.0 == 1 would otherwise pick a note."""
    if not all(type(v) is int for v in values):
        raise SessionError("That note cannot be pinned there.")


def _neighbour(old: Score, deleted: int, new: Score) -> int | None:
    """The note to focus after ``deleted`` is gone: the nearest in pitch in its column
    (same onset, not a grace note), else the first note of the next column, else None."""
    gone = old.by_id(deleted)
    place = (gone.onset, not gone.grace)  # grace columns come before the main one
    columns = [[new.by_id(i) for i in m.starting] for m in moments(new)]
    if not gone.grace:
        for notes in columns:
            if (notes[0].onset, not notes[0].grace) == place:
                return min(notes, key=lambda n: (abs(n.pitch - gone.pitch), n.id)).id
    for notes in columns:
        if (notes[0].onset, not notes[0].grace) > place:
            return min(n.id for n in notes)
    return None


def _has_note(score: Score, note_id: int) -> bool:
    try:
        score.by_id(note_id)
    except KeyError:
        return False
    return True


def _fitting_pins(pins: Pins, score: Score, inst: Instrument) -> Pins:
    """The pins whose note still exists and whose spot still sounds that note's pitch."""
    pitches = {n.id: n.pitch for n in score.notes}
    return {nid: spot for nid, spot in pins.items()
            if nid in pitches and spot in inst.positions(pitches[nid])}


def _read_notation(reading: PartReading, part: int, score: Score) -> NotationLayout | None:
    """The sheet music of ``part``, or None (logged) when it cannot be read.

    WHY never raise: the tab is the app's purpose; a file the tab can use must open
    even when something about its printed form defeats the notation reader.
    """
    try:
        notation = reading.notation()
        layout = notation_layout(score, build_notation(notation))
        return dataclasses.replace(layout, uneven_bars=uneven_bars(notation))
    except Exception:
        log.exception("the sheet music of part %d could not be read; showing the tab only", part + 1)
        return None


def _mtime(path: Path) -> int | None:
    """``path``'s modification time in nanoseconds, or None when it cannot be read."""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _timed_solve(score: Score, inst: Instrument, pins: Pins) -> tuple[Solution, int]:
    """Solve and measure it; the time (whole ms) is shown on the page to spot slow pieces."""
    start = time.perf_counter()
    solution = solve(score, inst, pins=pins or None)
    return solution, int((time.perf_counter() - start) * 1000)


def _reason(e: BaseException) -> str:
    """The player-facing reason a file could not be opened."""
    if isinstance(e, FileNotFoundError):
        return "the file does not exist."
    if isinstance(e, OSError):
        return "the file could not be read."
    text = str(e).strip() or "the file could not be read"
    return text if text.endswith(".") else text + "."


def _wrapped(message: str) -> SessionError:
    """Log the exception being handled, with its traceback, and return the SessionError to raise.

    Call only inside an ``except`` block.
    """
    log.exception("%s", message)
    return SessionError(message)
