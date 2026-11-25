"""Small builders shared by the solver tests."""
from fractions import Fraction

from tabsolver.score import Note, Score


def note(id, pitch, onset=0, dur=1, grace=False) -> Note:
    """Build a Note in measure "1"; ``beat`` is ``onset + 1``. Ints or Fractions accepted."""
    onset = Fraction(onset)
    return Note(id=id, pitch=pitch, onset=onset, duration=Fraction(dur),
                measure="1", beat=onset + 1, grace=grace)


def seq(*pitches) -> Score:
    """A melody of quarter notes, one per beat, with ids 0..n-1."""
    return Score.of(note(i, p, onset=i) for i, p in enumerate(pitches))
