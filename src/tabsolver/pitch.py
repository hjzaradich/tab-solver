"""Pitch names and sounding MIDI numbers.

Every pitch in the library is a sounding MIDI number (middle C = C4 = 60).
This module converts between those numbers and names such as ``F#3``.
"""

import re

# Semitone offset of each natural note above C.
_NATURAL = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

# Output always uses sharps, so every pitch has exactly one canonical name.
_SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# The letter may be lower case ("e2", "bb1" = B-flat 1); the accidental is always # or b.
_PITCH_RE = re.compile(r"([A-Ga-g])([#b]?)(-?\d+)")


def parse_pitch(text: str) -> int:
    """Return the MIDI number for a name like ``C4``, ``F#3``, ``Bb1`` or ``e2``.

    Accepts one letter A-G (either case), an optional single ``#`` or ``b``, and an
    integer octave. Raises ValueError for anything else.
    """
    match = _PITCH_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"not a pitch name: {text!r}")
    letter, accidental, octave = match.groups()
    semitone = _NATURAL[letter.upper()] + {"": 0, "#": 1, "b": -1}[accidental]
    # MIDI octaves start at C-1 = 0, hence the +1.
    return (int(octave) + 1) * 12 + semitone


def pitch_letter(midi: int) -> str:
    """Return the note name without octave (sharps only), e.g. 54 -> ``F#``."""
    return _SHARP_NAMES[midi % 12]


def pitch_name(midi: int) -> str:
    """Return the note name with octave (sharps only), e.g. 54 -> ``F#3``."""
    return f"{pitch_letter(midi)}{midi // 12 - 1}"
