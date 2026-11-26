"""The instrument as the player sets it up: a plain, JSON-friendly description.

``InstrumentConfig`` is validated on the way in (``from_dict``) and turned into
a solver ``Instrument`` by ``build``; the solver's own ``ValueError`` messages
pass through unchanged.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Mapping

from tabsolver.instrument import PRESETS, Instrument, custom
from tabsolver.pitch import parse_pitch, pitch_name


def _tuning_of(inst: Instrument) -> str:
    # Tunings are written highest-numbered string first; open_strings is string 1 first.
    return " ".join(pitch_name(p) for p in reversed(inst.open_strings))


def _is_int(value: object) -> bool:
    # bool is an int subclass; a True capo is a mistake, not a 1.
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class InstrumentConfig:
    """Instrument choice plus the player's overrides."""

    preset: str | None = "guitar"  # key of PRESETS, or None for a custom tuning
    tuning: str = "E2 A2 D3 G3 B3 E4"  # highest-numbered string first; custom only
    frets: int = 19
    capo: int = 0
    open_reach: int = 5
    barre_reach: int = 4
    octave_shift: int | None = None  # None = auto

    @classmethod
    def from_preset(cls, name: str) -> "InstrumentConfig":
        """Config with the numbers and tuning of a built-in preset."""
        if name not in PRESETS:
            raise ValueError(f"Unknown instrument: {name}")
        p = PRESETS[name]
        return cls(
            preset=name,
            tuning=_tuning_of(p),
            frets=p.frets,
            open_reach=p.open_reach,
            barre_reach=p.barre_reach,
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> "InstrumentConfig":
        """Validate a dict (e.g. from JSON); unknown keys are ignored."""
        defaults = cls()
        values: dict[str, object] = {}
        for f in dataclasses.fields(cls):
            value = data.get(f.name, getattr(defaults, f.name))
            if f.name == "preset":
                if value is not None and not isinstance(value, str):
                    raise ValueError("preset must be text or empty")
            elif f.name == "tuning":
                if not isinstance(value, str):
                    raise ValueError("tuning must be text")
            elif f.name == "octave_shift":
                if value is not None:
                    if not _is_int(value):
                        raise ValueError("octave_shift must be a whole number or empty")
                    if not -3 <= value <= 3:
                        raise ValueError("octave_shift must be between -3 and 3")
            elif not _is_int(value):
                raise ValueError(f"{f.name} must be a whole number")
            values[f.name] = value
        return cls(**values)

    def to_dict(self) -> dict:
        """Plain dict for JSON."""
        return dataclasses.asdict(self)

    def build(self) -> Instrument:
        """The solver instrument; octave_shift is applied by the caller, not here."""
        if self.preset is not None:
            if self.preset not in PRESETS:
                raise ValueError(f"Unknown instrument: {self.preset}")
            return dataclasses.replace(
                PRESETS[self.preset],
                frets=self.frets,
                capo=self.capo,
                open_reach=self.open_reach,
                barre_reach=self.barre_reach,
            )
        # A custom tuning is assumed to be a guitar-family instrument, written an octave
        # above where it sounds (like every preset); Octave "As written" covers the rest.
        return custom(
            self.tuning,
            written_octave_shift=-1,
            frets=self.frets,
            capo=self.capo,
            open_reach=self.open_reach,
            barre_reach=self.barre_reach,
        )

    def tuning_text(self) -> str:
        """Tuning as pitch names, highest-numbered string first, single-spaced."""
        if self.preset is not None:
            if self.preset not in PRESETS:
                raise ValueError(f"Unknown instrument: {self.preset}")
            return _tuning_of(PRESETS[self.preset])
        return " ".join(pitch_name(parse_pitch(n)) for n in self.tuning.split())


# What the instrument picker shows for each preset; a preset missing here shows its name.
PRESET_LABELS = {
    "guitar": "Guitar",
    "guitar-drop-d": "Guitar, drop D",
    "guitar-7": "7-string guitar",
    "bass-4": "Bass, 4 strings",
    "bass-5": "Bass, 5 strings",
}


def preset_list() -> list[dict]:
    """The built-in presets, in PRESETS order, for the instrument picker."""
    return [
        {
            "id": key,
            "name": p.name,
            "label": PRESET_LABELS.get(key, p.name),
            "tuning": _tuning_of(p),
            "frets": p.frets,
            "open_reach": p.open_reach,
            "barre_reach": p.barre_reach,
        }
        for key, p in PRESETS.items()
    ]
