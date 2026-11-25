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


def xml_note(step, octave, dur=1, *, alter=0, chord=False, grace=False, tie=None, voice=1) -> str:
    """One MusicXML <note>. ``tie`` is None, "start", "stop" or "both"; a grace note has no duration."""
    parts = ["<note>"]
    if grace:
        parts.append("<grace/>")
    if chord:
        parts.append("<chord/>")
    parts.append(f"<pitch><step>{step}</step>")
    if alter:
        parts.append(f"<alter>{alter}</alter>")
    parts.append(f"<octave>{octave}</octave></pitch>")
    if not grace:
        parts.append(f"<duration>{dur}</duration>")
    if tie in ("stop", "both"):
        parts.append('<tie type="stop"/>')
    if tie in ("start", "both"):
        parts.append('<tie type="start"/>')
    parts.append(f"<voice>{voice}</voice></note>")
    return "".join(parts)


def xml_score(measures: list[str], attributes: str = "<divisions>1</divisions>") -> str:
    """A score-partwise document with one part "P1"; measures are numbered from 1.

    ``attributes`` goes inside the <attributes> element of measure 1.
    """
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<score-partwise>",
           '<part-list><score-part id="P1"><part-name>Guitar</part-name></score-part></part-list>',
           '<part id="P1">']
    for i, body in enumerate(measures, start=1):
        attrs = f"<attributes>{attributes}</attributes>" if i == 1 else ""
        out.append(f'<measure number="{i}">{attrs}{body}</measure>')
    out.append("</part></score-partwise>")
    return "".join(out)
