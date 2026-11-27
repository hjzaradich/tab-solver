"""Which bars of a scanned piece do not add up to their time signature.

A scanning program that misses a note or a rest, or misreads a note's length, usually
leaves a bar whose notes no longer fill it: in 4/4 a voice then holds 3 beats, or 5.
``uneven_bars`` finds those bars so the page can mark them and the player knows where to
look. It cannot see a wrong pitch, or a note missing from inside a chord: those leave the
count unchanged.

Pure functions, no I/O. The session shows the result for scanned documents only (see
``Session._score_view``): a file written by a notation program may leave a second voice
unfinished on purpose, and marking that would be a false alarm.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Mapping

from tabsolver.musicxml import Notation

__all__ = ["UnevenBar", "bar_hints", "uneven_bars"]

_MAX_LISTED = 12  # bar numbers named in a hint before "and N more"
_ZERO = Fraction(0)


@dataclass(frozen=True)
class UnevenBar:
    """A bar that does not add up: the ``message`` for the player, and whether it looks
    like nothing worse than an unread rest (``rest_only``, see ``uneven_bars``)."""

    message: str
    rest_only: bool


@dataclass
class _Voice:
    """What one voice holds in one bar."""

    notes: dict[Fraction, Fraction]  # start -> length; a chord's notes share one entry
    rests: Fraction = _ZERO          # total length of its rests
    first: Fraction | None = None    # where its first note or rest starts
    end: Fraction = _ZERO            # where its last note or rest ends

    def add(self, onset: Fraction, duration: Fraction) -> None:
        self.first = onset if self.first is None else min(self.first, onset)
        self.end = max(self.end, onset + duration)

    @property
    def total(self) -> Fraction:
        return sum(self.notes.values(), _ZERO) + self.rests


def uneven_bars(notation: Notation) -> dict[str, UnevenBar]:
    """Measure number -> ``UnevenBar``, for every bar that does not add up, in order.

    A bar adds up when each of its voices holds exactly as many beats as the time
    signature in force says (notes and printed rests; the notes of a chord count once;
    grace notes count nothing). Bars before any time signature, and bars without a note
    or a rest, are never listed. The first and the last bar are not listed when all
    their voices agree on a shorter length: that is a pickup bar, or the bar that
    completes one.

    ``rest_only`` is True when every voice that is off merely stops early, and each
    voice that does fill the bar has only rests from there on. WHY: printed music gives
    every voice its own rest, one above the other, and scanners often read just one of
    the two. Nothing is then wrong with the notes, so the tab is right.
    """
    bars: dict[int, dict[str, _Voice]] = {}
    for note in notation.notes:
        if not note.grace:
            voice = bars.setdefault(note.measure_index, {}).setdefault(note.voice, _Voice({}))
            voice.notes[note.onset] = max(voice.notes.get(note.onset, _ZERO), note.duration)
            voice.add(note.onset, note.duration)
    for rest in notation.rests:
        voice = bars.setdefault(rest.measure_index, {}).setdefault(rest.voice, _Voice({}))
        voice.rests += rest.duration
        voice.add(rest.onset, rest.duration)

    found: dict[str, UnevenBar] = {}
    time: tuple[int, int] | None = None
    last = len(notation.measures) - 1
    for index, measure in enumerate(notation.measures):
        if measure.time is not None:
            time = measure.time
        voices = list(bars.get(index, {}).values())
        if time is None or time[0] <= 0 or time[1] <= 0 or not voices:
            continue
        beats, beat_type = time
        full = Fraction(beats * 4, beat_type)  # the bar's length in quarter notes
        totals = [voice.total for voice in voices]
        off = sorted({total for total in totals if total != full})
        if not off:
            continue
        if index in (0, last) and len(set(totals)) == 1 and totals[0] < full:
            continue  # a pickup bar, or the short bar that completes one
        counts = [_count(total * beat_type / 4) for total in off]  # in beats of the time signature
        message = _sentence(measure.number, counts, beats, several=len(voices) > 1)
        found[measure.number] = UnevenBar(message, _rest_only(voices, measure.onset, full))
    return found


def _rest_only(voices: list[_Voice], start: Fraction, full: Fraction) -> bool:
    """Whether every voice that is off just stops early while the complete ones rest (see ``uneven_bars``)."""
    complete = [voice for voice in voices if voice.total == full]
    if not complete:
        return False
    for voice in voices:
        if voice.total == full:
            continue
        # It must run from the bar line without a gap or an overlap, and only be too short.
        if voice.total > full or voice.first != start or voice.end - start != voice.total:
            return False
        if any(onset + length > voice.end for other in complete for onset, length in other.notes.items()):
            return False
    return True


def _sentence(number: str, counts: list[str], beats: int, *, several: bool) -> str:
    """What is wrong with bar ``number``: the beat counts that differ from ``beats``."""
    if len(counts) > 1:
        return f"Bar {number}: its voices add up to {_join(counts)} beats, not {beats}."
    unit = "beat" if counts[0] == "1" else "beats"
    if several:
        return f"Bar {number}: a voice adds up to {counts[0]} {unit}, not {beats}."
    return f"Bar {number} adds up to {counts[0]} {unit}, not {beats}."


def _count(beats: Fraction) -> str:
    """A beat count as the player would say it: ``3``, ``2.5``, ``2.67``."""
    return str(beats.numerator) if beats.denominator == 1 else f"{float(beats):.3g}"


def _join(words: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _names(numbers: list[str]) -> str:
    """Bar numbers for a sentence: all of them, or the first few "and N more"."""
    if len(numbers) <= _MAX_LISTED:
        return _join(numbers)
    return f"{', '.join(numbers[:_MAX_LISTED])} and {len(numbers) - _MAX_LISTED} more"


def bar_hints(bars: Mapping[str, UnevenBar]) -> list[str]:
    """The sentences for the Problems panel about the bars of ``uneven_bars``; ``[]`` when there are none.

    The first names the bars the page marks; the second the ``rest_only`` ones, which it does not mark.
    """
    marked = [number for number, bar in bars.items() if not bar.rest_only]
    mild = [number for number, bar in bars.items() if bar.rest_only]
    hints = []
    if len(marked) == 1:
        hints.append(f"Bar {marked[0]} does not add up to its time signature: a note or a rest is probably "
                     "missing or misread there. It is marked ≠ above the tab.")
    elif marked:
        hints.append(f"{len(marked)} bars do not add up to their time signature (bars {_names(marked)}): "
                     "notes or rests are probably missing or misread there. They are marked ≠ above the tab.")
    if mild:
        where = f"bar {mild[0]}" if len(mild) == 1 else f"bars {_names(mild)}"
        hints.append(f"In {where} a voice stops early where the other one rests. Probably only a rest "
                     "was not read, which does not change the tab.")
    return hints
