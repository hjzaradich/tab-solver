"""Where the app keeps its files, and the small persisted user settings.

``data_dir()`` is the single answer to "where do we write?"; ``Settings`` is
the JSON file inside it (scanner and MuseScore locations, which scanner reads
pages, last instrument, whether the sheet music is shown). Loading never raises: a damaged file is set aside.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path

from tabapp.scan import ENGINE_CHOICES

APP_NAME = "TabSolver"


def data_dir() -> Path:
    """Return the app's data folder, creating it if missing.

    ``$TABSOLVER_HOME`` wins, then ``%APPDATA%\\TabSolver``, then ``~/.tabsolver``.
    The environment is read on every call so tests can redirect it.
    """
    home = os.environ.get("TABSOLVER_HOME")
    if home:
        path = Path(home)
    elif os.environ.get("APPDATA"):
        path = Path(os.environ["APPDATA"]) / APP_NAME
    else:
        path = Path.home() / ".tabsolver"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Settings:
    """User settings that survive between runs."""

    audiveris_path: str = ""  # "" means auto-detect
    homr_path: str = ""  # "" means auto-detect
    scan_engine: str = "auto"  # which program reads pages: one of scan.ENGINE_CHOICES
    musescore_path: str = ""  # "" means auto-detect
    instrument: dict | None = None  # last InstrumentConfig.to_dict()
    show_notation: bool = False  # draw the sheet music above the tab

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        """Read settings; a missing file gives defaults, a bad one is set aside."""
        path = path or data_dir() / "settings.json"
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return cls()
        except (OSError, UnicodeDecodeError):
            return cls._set_aside(path)
        try:
            data = json.loads(text)
        except ValueError:
            return cls._set_aside(path)
        if not isinstance(data, dict):
            return cls._set_aside(path)
        defaults = cls()
        values = {}
        for f in fields(cls):
            value = data.get(f.name, getattr(defaults, f.name))
            if f.name in ("audiveris_path", "homr_path", "musescore_path"):
                ok = isinstance(value, str)
            elif f.name == "scan_engine":
                ok = isinstance(value, str) and value in ENGINE_CHOICES
            elif f.name == "show_notation":
                ok = isinstance(value, bool)
            else:
                ok = value is None or isinstance(value, dict)
            values[f.name] = value if ok else getattr(defaults, f.name)
        return cls(**values)

    @staticmethod
    def _set_aside(path: Path) -> "Settings":
        # Keep the broken file for the player to inspect instead of overwriting it.
        try:
            os.replace(path, path.with_name(path.name + ".bad"))
        except OSError:
            pass
        return Settings()

    def save(self, path: Path | None = None) -> None:
        """Write atomically (temp file, then replace) so a crash cannot truncate it."""
        path = path or data_dir() / "settings.json"
        tmp = path.with_name(path.name + ".tmp")
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
