"""Score model: notes with sounding pitches and timing, and the "moments" the solver walks.

Responsible only for describing what is played and when. It knows nothing about
strings, frets or file formats. All times are in quarter notes from the start.
"""
from __future__ import annotations

from dataclasses import dataclass, field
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
    # id -> note, built once. WHY: by_id is called per note while building views and tab;
    # a scan made that quadratic. Left out of __init__, ==, hash and repr, so a Score
    # still compares, hashes and prints by its notes alone.
    _by_id: dict[int, Note] = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self) -> None:
        # The dataclass is frozen, so the cache is set past its __setattr__. On a repeated
        # id the first note wins, as it did when by_id scanned the notes in order.
        by_id: dict[int, Note] = {}
        for n in self.notes:
            by_id.setdefault(n.id, n)
        object.__setattr__(self, "_by_id", by_id)

    @classmethod
    def of(cls, notes: Iterable[Note]) -> "Score":
        """Build a Score, sorting notes so grace notes precede normal notes at the same onset."""
        return cls(tuple(sorted(notes, key=lambda n: (n.onset, not n.grace, n.id))))

    def by_id(self, note_id: int) -> Note:
        """Return the note with this id; raise KeyError if absent."""
        return self._by_id[note_id]


@dataclass(frozen=True)
class Moment:
    """A point in time at which at least one note begins."""
    index: int
    onset: Fraction
    starting: tuple[int, ...]   # ids of notes that begin here
    sounding: tuple[int, ...]   # starting ids plus ids still ringing, sorted
    # Quarter notes of silence right before this moment: its onset minus the latest end of
    # any earlier note, never below 0; 0 for the first moment.
    rest_before: Fraction = Fraction(0)


def moments(score: Score) -> list[Moment]:
    """Split a score into moments.

    One moment per distinct onset among non-grace notes; each grace note gets a
    moment of its own, placed before the normal moment at the same onset (in id
    order). A note rings into a later moment while ``onset + duration > moment.onset``;
    a grace note never rings on (its duration is 0). ``rest_before`` is the silence since
    the latest end of any earlier note (a grace note ends where it starts).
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
    latest_end: Fraction | None = None   # the latest end of any note seen so far
    for group in groups:
        onset = group[0].onset
        # Strictly later end than this onset keeps a note alive; ending exactly here frees it.
        ringing = [n for n in ringing if n.onset + n.duration > onset]
        starting = tuple(n.id for n in group)
        sounding = tuple(sorted(starting + tuple(n.id for n in ringing)))
        rest = Fraction(0) if latest_end is None else max(Fraction(0), onset - latest_end)
        result.append(Moment(len(result), onset, starting, sounding, rest))
        ringing.extend(n for n in group if not n.grace)
        for n in group:
            end = n.onset + n.duration
            if latest_end is None or end > latest_end:
                latest_end = end
    return result
