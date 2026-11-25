"""Score model: notes with sounding pitches and timing, and the "moments" the solver walks.

Responsible only for describing what is played and when. It knows nothing about
strings, frets or file formats. All times are in quarter notes from the start.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable


@dataclass(frozen=True)
class Note:
    """One written note. ``pitch`` is a sounding MIDI number (middle C = 60)."""
    id: int
    pitch: int
    onset: Fraction
    duration: Fraction            # 0 for a grace note
    measure: str = "1"            # MusicXML measure number at the onset
    beat: Fraction = Fraction(1)  # 1-based quarter-note position in the measure
    grace: bool = False


@dataclass(frozen=True)
class Score:
    """An ordered collection of notes, sorted by (onset, grace first, id)."""
    notes: tuple[Note, ...]

    @classmethod
    def of(cls, notes: Iterable[Note]) -> "Score":
        """Build a Score, sorting notes so grace notes precede normal notes at the same onset."""
        return cls(tuple(sorted(notes, key=lambda n: (n.onset, not n.grace, n.id))))

    def by_id(self, note_id: int) -> Note:
        """Return the note with this id; raise KeyError if absent."""
        for n in self.notes:
            if n.id == note_id:
                return n
        raise KeyError(note_id)


@dataclass(frozen=True)
class Moment:
    """A point in time at which at least one note begins."""
    index: int
    onset: Fraction
    starting: tuple[int, ...]   # ids of notes that begin here
    sounding: tuple[int, ...]   # starting ids plus ids still ringing, sorted


def moments(score: Score) -> list[Moment]:
    """Split a score into moments.

    One moment per distinct onset among non-grace notes; each grace note gets a
    moment of its own, placed before the normal moment at the same onset (in id
    order). A note rings into a later moment while ``onset + duration > moment.onset``;
    a grace note never rings on (its duration is 0).
    """
    # Groups of starting notes in time order. Score.of already puts grace notes
    # first within an onset, so a grace note becomes its own group before the chord.
    groups: list[list[Note]] = []
    for n in score.notes:
        if (not n.grace and groups and not groups[-1][0].grace
                and groups[-1][0].onset == n.onset):
            groups[-1].append(n)
        else:
            groups.append([n])

    result: list[Moment] = []
    ringing: list[Note] = []
    for group in groups:
        onset = group[0].onset
        # Strictly later end than this onset keeps a note alive; ending exactly here frees it.
        ringing = [n for n in ringing if n.onset + n.duration > onset]
        starting = tuple(n.id for n in group)
        sounding = tuple(sorted(starting + tuple(n.id for n in ringing)))
        result.append(Moment(len(result), onset, starting, sounding))
        ringing.extend(n for n in group if not n.grace)
    return result
