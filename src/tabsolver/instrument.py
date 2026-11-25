"""Fretted instruments and the geometry of what a hand can reach.

Defines ``Instrument`` (tuning, neck length, capo, reach limits), the built-in
presets, a ``custom`` factory, and the fret-spacing / reach rules the solver
uses to decide whether two fretted notes can be held at once.

Strings are numbered as players number them: string 1 is index 0 of
``open_strings``. Frets in ``positions`` are relative to the capo; the reach
functions take absolute frets (relative fret + capo).
"""

from dataclasses import dataclass

from tabsolver.pitch import parse_pitch


@dataclass(frozen=True)
class Instrument:
    """A fretted instrument.

    ``open_reach`` / ``barre_reach`` are the highest absolute fret the pinky
    can hold while the index finger is on fret 1, without / with a barre.
    ``written_octave_shift`` is the number of octaves from written to sounding
    pitch (guitar and bass sound an octave below the written note).
    """

    name: str
    open_strings: tuple[int, ...]  # sounding MIDI, index 0 = string 1
    frets: int  # highest fret on the neck (absolute)
    capo: int = 0
    open_reach: int = 5
    barre_reach: int = 4
    written_octave_shift: int = -1

    def __post_init__(self) -> None:
        if not self.open_strings:
            raise ValueError("an instrument needs at least one string")
        if self.frets < 1:
            raise ValueError("frets must be at least 1")
        if not 0 <= self.capo < self.frets:
            raise ValueError("capo must be between 0 and frets - 1")
        # A reach below 2 would make even an index-to-middle stretch impossible.
        if self.open_reach < 2 or self.barre_reach < 2:
            raise ValueError("reach values must be at least 2")

    def positions(self, pitch: int) -> list[tuple[int, int]]:
        """Return every ``(string, fret)`` that sounds ``pitch``, by string.

        Frets are relative to the capo (0 = the capoed open string).
        """
        found = []
        for index, open_pitch in enumerate(self.open_strings):
            fret = pitch - (open_pitch + self.capo)
            if 0 <= fret <= self.frets - self.capo:
                found.append((index + 1, fret))
        return found


def _preset(name: str, tuning: str, frets: int, open_reach: int, barre_reach: int) -> Instrument:
    # Tunings are written highest-numbered string first, so reverse them.
    pitches = tuple(parse_pitch(n) for n in reversed(tuning.split()))
    return Instrument(name, pitches, frets, open_reach=open_reach, barre_reach=barre_reach)


PRESETS: dict[str, Instrument] = {
    inst.name: inst
    for inst in (
        _preset("guitar", "E2 A2 D3 G3 B3 E4", 19, 5, 4),
        _preset("guitar-drop-d", "D2 A2 D3 G3 B3 E4", 19, 5, 4),
        _preset("guitar-7", "B1 E2 A2 D3 G3 B3 E4", 24, 5, 4),
        _preset("bass-4", "E1 A1 D2 G2", 20, 4, 3),
        _preset("bass-5", "B0 E1 A1 D2 G2", 20, 4, 3),
    )
}


def custom(
    tuning: str,
    *,
    name: str = "custom",
    frets: int = 19,
    capo: int = 0,
    open_reach: int = 5,
    barre_reach: int = 4,
    written_octave_shift: int = 0,
) -> Instrument:
    """Build an instrument from a space-separated tuning, highest-numbered string first."""
    pitches = tuple(parse_pitch(n) for n in reversed(tuning.split()))
    return Instrument(
        name, pitches, frets, capo, open_reach, barre_reach, written_octave_shift
    )


def fret_x(abs_fret: int) -> float:
    """Distance of a fret from the nut as a fraction of the scale length."""
    return 1 - 2 ** (-abs_fret / 12)


def reach_limit(inst: Instrument, lower_finger: int, upper_finger: int, barre: bool) -> float:
    """Largest physical span (in ``fret_x`` units) between two fingers.

    The full-hand span S is measured from fret 1 to the reach fret; fingers
    covering fewer of the four finger slots get a proportional share.
    """
    reach = inst.barre_reach if barre else inst.open_reach
    span = fret_x(reach) - fret_x(1)
    return span * (upper_finger - lower_finger + 1) / 4


def within_reach(
    inst: Instrument, fret_lo: int, finger_lo: int, fret_hi: int, finger_hi: int, barre: bool
) -> bool:
    """True if the hand can hold both notes. Frets are absolute (capo included)."""
    distance = fret_x(fret_hi) - fret_x(fret_lo)
    return distance <= reach_limit(inst, finger_lo, finger_hi, barre) + 1e-9
