"""The ``.tabproj`` project file: a piece, its instrument, part and pins in one JSON file.

This module only reads and writes the format. Opening a project as the current
document (and refusing it without side effects) is the session's job.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from tabapp.instrument_config import InstrumentConfig

PROJECT_SUFFIX = ".tabproj"
_FORMAT = "tabsolver-project"
_VERSION = 1
_NOT_A_PROJECT = "not a Tab Solver project file."
_MAX_ID_DIGITS = 9   # note ids are small; this keeps int() well inside its limits
_MAX_SPOT = 999      # no instrument has a string or fret anywhere near this
_TOO_NEW = "made by a newer version of Tab Solver."


@dataclass(frozen=True)
class ProjectData:
    """Everything a project file holds."""

    name: str                    # display name of the original file
    musicxml: str                # uncompressed MusicXML text
    instrument: InstrumentConfig
    part: int
    pins: dict[int, tuple[int, int]]  # note id -> (string, fret)


def project_bytes(data: ProjectData) -> bytes:
    """The UTF-8 JSON content of a project file for ``data``."""
    doc = {
        "format": _FORMAT,
        "version": _VERSION,
        "name": data.name,
        "musicxml": data.musicxml,
        "instrument": data.instrument.to_dict(),
        "part": data.part,
        "pins": {str(nid): list(spot) for nid, spot in sorted(data.pins.items())},
    }
    return json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8")


def save_project(dst: Path, data: ProjectData) -> None:
    """Write ``data`` to ``dst`` (overwriting); OSError propagates."""
    Path(dst).write_bytes(project_bytes(data))


def load_project(path: Path) -> ProjectData:
    """Read a version-1 project file.

    Raises ``ValueError`` with a player-facing message for anything that is not one
    (bad JSON, wrong format, missing or mistyped keys) or that is from a newer
    version; ``OSError`` propagates when the file cannot be read.
    """
    raw = Path(path).read_bytes()
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError:  # JSONDecodeError and UnicodeDecodeError are both ValueErrors
        raise ValueError(_NOT_A_PROJECT) from None
    if not isinstance(doc, dict) or doc.get("format") != _FORMAT:
        raise ValueError(_NOT_A_PROJECT)
    version = doc.get("version")
    if not _is_int(version):
        raise ValueError(_NOT_A_PROJECT)
    if version > _VERSION:
        raise ValueError(_TOO_NEW)
    try:
        name, text, part = doc["name"], doc["musicxml"], doc["part"]
        instrument, pins = doc["instrument"], doc["pins"]
    except KeyError:
        raise ValueError(_NOT_A_PROJECT) from None
    if (version < 1 or not isinstance(name, str) or not isinstance(text, str)
            or not _encodable(name) or not _encodable(text)
            or not _is_int(part) or part < 0
            or not isinstance(instrument, dict) or not isinstance(pins, dict)):
        raise ValueError(_NOT_A_PROJECT)
    try:
        config = InstrumentConfig.from_dict(instrument)
    except ValueError:
        raise ValueError(_NOT_A_PROJECT) from None
    return ProjectData(name, text, config, part, _parse_pins(pins))


def _encodable(text: str) -> bool:
    """False for text with lone surrogates: legal in JSON, but it cannot be written as UTF-8."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _is_int(value: object) -> bool:
    # bool is an int subclass; `true` is not a part number.
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_pins(pins: dict) -> dict[int, tuple[int, int]]:
    """``{"<id>": [string, fret]}`` as ``{id: (string, fret)}``; ValueError if malformed."""
    result: dict[int, tuple[int, int]] = {}
    for key, spot in pins.items():
        # int() would also take " 3" or "+3", and a huge digit string raises Python's own error.
        if not (key.isascii() and key.isdigit() and len(key) <= _MAX_ID_DIGITS):
            raise ValueError(_NOT_A_PROJECT)
        nid = int(key)
        if (not isinstance(spot, list) or len(spot) != 2
                or not all(_is_int(x) and 0 <= x <= _MAX_SPOT for x in spot)):
            raise ValueError(_NOT_A_PROJECT)
        result[nid] = (spot[0], spot[1])
    return result
