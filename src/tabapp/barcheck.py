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

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from typing import Mapping

from tabsolver.musicxml import Notation

__all__ = ["UnevenBar", "bar_hints", "uneven_bars"]

_MAX_LISTED = 12  # bar numbers named in a hint before "and N more"
# How the page shows such a bar (drawMeasureNumber in web/tabview.js).
_MARK = "Such a bar has ≠ after its number above the tab."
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
    bar_rest: bool = False           # it holds a whole-bar rest
    items: int = 0                   # how many notes (chords once) and rests it holds

    def add(self, onset: Fraction, duration: Fraction) -> None:
        self.first = onset if self.first is None else min(self.first, onset)
        self.end = max(self.end, onset + duration)

    def total(self, full: Fraction) -> Fraction:
        """How much of a bar of length ``full`` it holds."""
        # WHY: a whole-bar rest fills its bar whatever length the file gives it (a whole
        # rest is written with 4 quarters in a 3/4 bar too).
        if self.bar_rest and self.items == 1:
            return full
        return sum(self.notes.values(), _ZERO) + self.rests


def uneven_bars(notation: Notation) -> dict[str, UnevenBar]:
    """Measure number -> ``UnevenBar``, for every bar that does not add up, in order.

    A bar adds up when each of its voices holds exactly as many beats as the time
    signature in force says (notes and printed rests; the notes of a chord count once;
    grace notes count nothing). Bars before any time signature, and bars without a note
    or a rest, are never listed. Nor are:

    - the first and the last bar when all their voices agree on a shorter length (a
      pickup bar, or the bar that completes one);
    - two neighbouring bars whose voices all agree on a shorter length when the two
      lengths together make one full bar (a bar split in two by a repeat sign);
    - a bar whose number another bar of the part has too (the page knows a bar by its
      number, so a mark on one would show on both);
    - a bar with a note or rest that names no voice (the count per voice is then unknown).

    ``rest_only`` is True when every voice that is off merely stops early, and each
    voice that does fill the bar has only rests from there on. WHY: printed music gives
    every voice its own rest, one above the other, and scanners often read just one of
    the two. Nothing is then wrong with the notes, so the tab is right.
    """
    bars: dict[int, dict[str, _Voice]] = {}
    for note in notation.notes:
        if not note.grace:
            voice = bars.setdefault(note.measure_index, {}).setdefault(note.voice, _Voice({}))
            if note.onset not in voice.notes:
                voice.items += 1
            voice.notes[note.onset] = max(voice.notes.get(note.onset, _ZERO), note.duration)
            voice.add(note.onset, note.duration)
    for rest in notation.rests:
        voice = bars.setdefault(rest.measure_index, {}).setdefault(rest.voice, _Voice({}))
        voice.rests += rest.duration
        voice.items += 1
        voice.bar_rest = voice.bar_rest or rest.whole_measure
        voice.add(rest.onset, rest.duration)

    # First what every bar holds, then which bars to list: a split bar needs its neighbour.
    held: dict[int, tuple[tuple[int, int], Fraction, list[_Voice], list[Fraction]]] = {}
    time: tuple[int, int] | None = None
    for index, measure in enumerate(notation.measures):
        if measure.time is not None:
            time = measure.time
        by_name = bars.get(index, {})
        if time is None or time[0] <= 0 or time[1] <= 0 or not by_name or "" in by_name:
            continue
        full = Fraction(time[0] * 4, time[1])  # the bar's length in quarter notes
        voices = list(by_name.values())
        held[index] = (time, full, voices, [voice.total(full) for voice in voices])

    def short(index: int) -> Fraction | None:
        """The length all voices of bar ``index`` agree on when it is less than a full bar."""
        if index not in held:
            return None
        _, full, _, totals = held[index]
        return totals[0] if len(set(totals)) == 1 and totals[0] < full else None

    def split(index: int) -> bool:
        """Whether bar ``index`` and a neighbour are the two halves of one bar."""
        mine = short(index)
        return mine is not None and any(
            other in held and held[other][1] == held[index][1] and short(other) is not None
            and mine + short(other) == held[index][1] for other in (index - 1, index + 1))

    numbers = Counter(measure.number for measure in notation.measures)
    found: dict[str, UnevenBar] = {}
    last = len(notation.measures) - 1
    for index, ((beats, beat_type), full, voices, totals) in held.items():
        measure = notation.measures[index]
        off = sorted({total for total in totals if total != full})
        if not off or numbers[measure.number] > 1:
            continue
        if (index in (0, last) and short(index) is not None) or split(index):
            continue  # a pickup bar, the bar that completes one, or half of a split bar
        counts = [_count(total * beat_type / 4) for total in off]  # in beats of the time signature
        message = _sentence(measure.number, counts, beats, several=len(voices) > 1)
        found[measure.number] = UnevenBar(message, _rest_only(voices, totals, measure.onset, full))
    return found


def _rest_only(voices: list[_Voice], totals: list[Fraction], start: Fraction, full: Fraction) -> bool:
    """Whether every voice that is off just stops early while the complete ones rest (see ``uneven_bars``)."""
    complete = [voice for voice, total in zip(voices, totals) if total == full]
    if not complete:
        return False
    for voice, total in zip(voices, totals):
        if total == full:
            continue
        # It must run from the bar line without a gap or an overlap, and only be too short.
        if total > full or voice.first != start or voice.end - start != total:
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
                     f"missing or misread there. {_MARK}")
    elif marked:
        hints.append(f"{len(marked)} bars do not add up to their time signature (bars {_names(marked)}): "
                     f"notes or rests are probably missing or misread there. {_MARK}")
    if mild:
        where = f"bar {mild[0]}" if len(mild) == 1 else f"bars {_names(mild)}"
        hints.append(f"In {where} a voice stops early where the other one rests. Probably only a rest "
                     "was not read, and the tab is right; a note missing at the end of that voice "
                     "would look the same.")
    return hints
