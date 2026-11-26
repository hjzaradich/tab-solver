"""The instrument as the player sets it up: a plain, JSON-friendly description.

``InstrumentConfig`` is validated on the way in (``from_dict``) and again by ``build``
(``check``), with messages written for the player; ``build`` turns it into a solver
``Instrument``. The solver's own (terser) messages are for the command line.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Mapping

from tabsolver.instrument import PRESETS, Instrument, custom
from tabsolver.pitch import parse_pitch, pitch_name


# The limits the player may set; the page's inputs use the same numbers.
FRETS_RANGE = (1, 36)
REACH_RANGE = (2, 12)
OCTAVE_RANGE = (-3, 3)
# WHY a cap: shape enumeration grows very fast with the string count, and it runs while
# the session lock is held, so a tuning with dozens of strings would freeze the app.
MAX_STRINGS = 12
_TUNING_HINT = "Write the tuning low string first, like E2 A2 D3 G3 B3 E4."


def _tuning_of(inst: Instrument) -> str:
    # Tunings are written highest-numbered string first; open_strings is string 1 first.
    return " ".join(pitch_name(p) for p in reversed(inst.open_strings))


def _is_int(value: object) -> bool:
    # bool is an int subclass; a True capo is a mistake, not a 1.
    return isinstance(value, int) and not isinstance(value, bool)


def _whole_number(label: str, value: object, lo: int, hi: int) -> None:
    """Raise ``ValueError("<label> must be a whole number from <lo> to <hi>.")`` unless it is one."""
    if not (_is_int(value) and lo <= value <= hi):
        raise ValueError(f"{label} must be a whole number from {lo} to {hi}.")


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
            values[f.name] = value
        config = cls(**values)
        config.check()
        return config

    def check(self) -> None:
        """Raise ``ValueError`` with a sentence for the player when a value is not allowed.

        The one place the limits are checked; ``from_dict`` and ``build`` both call it, so
        the solver's own checks never fire for a config.
        """
        _whole_number("Frets", self.frets, *FRETS_RANGE)
        _whole_number("Capo", self.capo, 0, self.frets - 1)
        _whole_number("Reach, open hand", self.open_reach, *REACH_RANGE)
        _whole_number("Reach, with barre", self.barre_reach, *REACH_RANGE)
        if self.octave_shift is not None:
            _whole_number("Octave", self.octave_shift, *OCTAVE_RANGE)
        if self.preset is None:  # a preset brings its own tuning; the text is not used
            tokens = self.tuning.split()
            if not tokens:
                raise ValueError("The tuning needs at least one string.")
            if len(tokens) > MAX_STRINGS:
                raise ValueError(f"A tuning can have at most {MAX_STRINGS} strings.")
            for token in tokens:
                try:
                    parse_pitch(token)
                except ValueError:
                    raise ValueError(f'"{token}" is not a note name. {_TUNING_HINT}') from None

    def to_dict(self) -> dict:
        """Plain dict for JSON."""
        return dataclasses.asdict(self)

    def build(self) -> Instrument:
        """The solver instrument; octave_shift is applied by the caller, not here."""
        self.check()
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
