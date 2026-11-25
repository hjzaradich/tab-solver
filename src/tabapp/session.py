"""The app's state and the commands that change it: ``Session`` IS the app.

A session holds the instrument, the open document (a plain-XML copy in a private
work folder), the solved score and the player's pins. Every public method takes
one lock, computes the new state completely, and only then swaps it in, so a
command that fails leaves everything as it was. What the page shows is built by
``view()``; the score part of it comes from ``viewmodel``.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from tabsolver.instrument import PRESETS, Instrument
from tabsolver.musicxml import list_parts, read_score, to_plain_xml, write_tab
from tabsolver.render import ascii_tab, format_flags
from tabsolver.score import Score
from tabsolver.solver import Solution, solve

from tabapp import __version__
from tabapp.instrument_config import InstrumentConfig, preset_list
from tabapp.project import PROJECT_SUFFIX, ProjectData, load_project, project_bytes
from tabapp.resources import sample_path
from tabapp.settings import Settings
from tabapp.viewmodel import build_score_view

log = logging.getLogger("tabapp")

Pins = dict[int, tuple[int, int]]  # note id -> (string, fret)

_MUSIC_SUFFIXES = (".musicxml", ".xml", ".mxl")
_SOURCE = "source.musicxml"      # the normalised copy every re-read uses
_INCOMING = "incoming.musicxml"  # where a file being opened is checked before it replaces _SOURCE
EXPORT_FORMATS = ("musicxml", "text", "project")
_CONFIG_FIELDS = frozenset(f.name for f in dataclasses.fields(InstrumentConfig))


class SessionError(Exception):
    """A command failed; the message is written for the player and is safe to show."""


@dataclass(frozen=True)
class _Document:
    """What the open document is, as opposed to what was computed from it."""

    kind: str                     # "musicxml" or "project" (a later task adds scans)
    name: str                     # display name, never used as a file name
    original: Path | None = None  # e.g. the scanned image a score came from


@dataclass(frozen=True)
class _Loaded:
    """The open document and everything computed from it; replaced whole, never edited."""

    doc: _Document
    parts: tuple[str, ...]
    part: int
    score: Score
    solution: Solution
    solve_ms: int


class Session:
    """The whole app state behind one lock. Every command returns the new ``view()``."""

    def __init__(self, settings: Settings | None = None, *, work_dir: Path | None = None) -> None:
        """Start from ``settings`` (default: ``Settings.load()``) with an empty document.

        ``work_dir`` (default: a fresh temporary folder) holds the session's copies of
        opened files; ``close()`` removes it.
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
        self._pins: Pins = {}
        self._notices: list[str] = []

    # --- Reading ---

    def view(self) -> dict:
        """Everything the page shows. Pending notices are returned once, then cleared."""
        with self._lock:
            notices, self._notices = self._notices, []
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
                # Placeholders until scanning exists (Task 5).
                "scan": {"state": "idle", "message": "", "file": ""},
                "scanner": {"path": "", "found": False, "download_url": ""},
            }

    def _document_view(self) -> dict | None:
        if self._loaded is None:
            return None
        doc = self._loaded.doc
        return {"name": doc.name, "kind": doc.kind, "parts": list(self._loaded.parts),
                "part": self._loaded.part, "has_original": doc.original is not None}

    def _score_view(self) -> dict | None:
        if self._loaded is None:
            return None
        score = build_score_view(self._loaded.score, self._loaded.solution, self._inst, self._pins)
        score["stats"]["solve_ms"] = self._loaded.solve_ms
        return score

    # --- Opening ---

    def open_path(self, path: Path, display_name: str | None = None) -> dict:
        """Open a file as the current document; all-or-nothing.

        ``display_name`` (default: the file's name) is what the page shows.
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
        if suffix not in _MUSIC_SUFFIXES + (PROJECT_SUFFIX,):
            raise SessionError(f"Cannot open {name}: this file type is not supported.")

    def _open_file(self, path: Path, name: str) -> None:
        """Dispatch on the lower-cased suffix (later tasks add projects and scans here)."""
        suffix = path.suffix.lower()
        self._check_supported(suffix, name)
        if suffix == PROJECT_SUFFIX:
            self._load_project(path, name)
        else:
            self._load_music(path, _Document(kind="musicxml", name=name))

    def _load_music(self, path: Path, doc: _Document, *, project: ProjectData | None = None,
                    label: str | None = None) -> None:
        """Make the MusicXML file at ``path`` the current document.

        The file is copied to plain XML, its parts listed and part 0 read and solved
        before anything changes; any failure raises ``SessionError`` and changes nothing.
        With ``project``, its instrument, part and pins are used instead (pins through
        the stale-pin filter) and the instrument becomes the session's, saved to settings.
        ``label`` (default: the document name) is what error messages call the file.
        """
        cfg, part = (project.instrument, project.part) if project else (self._cfg, 0)
        incoming = self._work_dir / _INCOMING
        try:
            # A plain open keeps the session's instrument, which is already built.
            inst = cfg.build() if project else self._inst
            to_plain_xml(path, incoming)
            parts = tuple(list_parts(incoming))
            if not parts:
                raise ValueError("the file has no parts.")
            if part >= len(parts):
                raise ValueError(f"This file has no part {part}.")
            score = self._read(incoming, cfg, inst, part)
            pins = _fitting_pins(project.pins, score, inst) if project else {}
            solution, ms = _timed_solve(score, inst, pins)
            os.replace(incoming, self._work_dir / _SOURCE)
        except (ValueError, OSError) as e:
            incoming.unlink(missing_ok=True)
            raise _wrapped(f"Cannot open {label or doc.name}: {_reason(e)}") from e
        except Exception as e:
            # Defensive: the reader promises ValueError/OSError, but a file the player picked
            # must never crash the app or leave a half-open document.
            incoming.unlink(missing_ok=True)
            raise _wrapped(f"Cannot open {label or doc.name}: the file could not be read.") from e
        self._loaded = _Loaded(doc, parts, part, score, solution, ms)
        self._pins = pins
        if project:
            self._cfg, self._inst = cfg, inst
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
                score = self._reread(cfg, inst, part)
                if part != self._loaded.part:
                    pins = {}  # note ids belong to a part, so no pin carries over
                else:
                    pins = _fitting_pins(self._pins, score, inst)
                solution, ms = _timed_solve(score, inst, pins)
                loaded = dataclasses.replace(self._loaded, part=part, score=score,
                                             solution=solution, solve_ms=ms)
            dropped = len(self._pins) - len(pins)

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
        try:
            self._settings.save()
        except OSError:
            log.exception("could not save settings")

    # --- Pins ---

    def pin(self, note_id: int, string: int, fret: int) -> dict:
        """Force a note onto ``(string, fret)`` and re-solve."""
        with self._lock:
            _check_pin_input(note_id, string, fret)
            if self._loaded is None:
                raise SessionError("Open a piece first.")
            try:
                note = self._loaded.score.by_id(note_id)
            except KeyError:
                raise SessionError("That note is not in this piece.") from None
            if (string, fret) not in self._inst.positions(note.pitch):
                raise SessionError(f"That note cannot be played on string {string}, fret {fret}.")
            self._resolve({**self._pins, note_id: (string, fret)})
            log.info("pinned note %d", note_id)
            return self.view()

    def unpin(self, note_id: int) -> dict:
        """Let the solver choose for this note again; unpinning an unpinned note is a no-op."""
        with self._lock:
            _check_pin_input(note_id)
            if self._loaded is not None and note_id in self._pins:
                self._resolve({k: v for k, v in self._pins.items() if k != note_id})
                log.info("unpinned note %d", note_id)
            return self.view()

    def clear_pins(self) -> dict:
        """Remove every pin and re-solve."""
        with self._lock:
            if self._loaded is not None and self._pins:
                self._resolve({})
                log.info("cleared pins")
            return self.view()

    def _resolve(self, pins: Pins) -> None:
        """Solve the open score with ``pins`` (already checked), then store both."""
        solution, ms = _timed_solve(self._loaded.score, self._inst, pins)
        self._loaded = dataclasses.replace(self._loaded, solution=solution, solve_ms=ms)
        self._pins = pins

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
                    write_tab(source, tmp, loaded.solution, part=loaded.part)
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

    def _read(self, source: Path, cfg: InstrumentConfig, inst: Instrument, part: int) -> Score:
        """Read ``part`` of ``source`` the way ``cfg``/``inst`` say; errors go to the caller."""
        return read_score(source, part=part, octave_shift=cfg.octave_shift,
                          default_octave_shift=inst.written_octave_shift)

    def _reread(self, cfg: InstrumentConfig, inst: Instrument, part: int) -> Score:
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
        """Remove the work folder. Safe to call twice."""
        with self._lock:
            shutil.rmtree(self._work_dir, ignore_errors=True)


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


def _check_pin_input(*values: object) -> None:
    """Pin arguments must be real ints: True == 1 and 1.0 == 1 would otherwise pick a note."""
    if not all(type(v) is int for v in values):
        raise SessionError("That note cannot be pinned there.")


def _fitting_pins(pins: Pins, score: Score, inst: Instrument) -> Pins:
    """The pins whose note still exists and whose spot still sounds that note's pitch."""
    pitches = {n.id: n.pitch for n in score.notes}
    return {nid: spot for nid, spot in pins.items()
            if nid in pitches and spot in inst.positions(pitches[nid])}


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
