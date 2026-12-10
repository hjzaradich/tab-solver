"""Small builders shared by the solver tests."""
import io
import struct
import zipfile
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


def xml_note(step, octave, dur=1, *, alter=0, chord=False, grace=False, tie=None, voice=1,
             type_=None, dots=0, stem=None, accidental=None, staff=None) -> str:
    """One MusicXML <note>. ``tie`` is None, "start", "stop" or "both"; a grace note has no duration.

    ``type_`` (<type>), ``dots`` (<dot/> elements), ``stem``, ``accidental`` and ``staff`` are
    written only when given.
    """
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
    parts.append(f"<voice>{voice}</voice>")
    if type_ is not None:
        parts.append(f"<type>{type_}</type>")
    parts.append("<dot/>" * dots)
    if accidental is not None:
        parts.append(f"<accidental>{accidental}</accidental>")
    if stem is not None:
        parts.append(f"<stem>{stem}</stem>")
    if staff is not None:
        parts.append(f"<staff>{staff}</staff>")
    parts.append("</note>")
    return "".join(parts)


def xml_rest(dur=1, *, voice=1, type_=None, dots=0, measure=False, staff=None) -> str:
    """One MusicXML rest; ``measure=True`` writes <rest measure="yes"/>."""
    rest = '<rest measure="yes"/>' if measure else "<rest/>"
    parts = [f"<note>{rest}<duration>{dur}</duration><voice>{voice}</voice>"]
    if type_ is not None:
        parts.append(f"<type>{type_}</type>")
    parts.append("<dot/>" * dots)
    if staff is not None:
        parts.append(f"<staff>{staff}</staff>")
    parts.append("</note>")
    return "".join(parts)


def xml_tab(note: str, string, fret) -> str:
    """The <note> text with a <string> and a <fret> put in before its closing </note>."""
    return note.replace(
        "</note>",
        f"<notations><technical><string>{string}</string><fret>{fret}</fret></technical>"
        "</notations></note>")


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


def mxl_bytes(score_text: str, *, method: int | None = None, encrypted: bool = False) -> bytes:
    """A stored (uncompressed) .mxl holding ``score_text`` as score.xml.

    ``method`` overwrites every member's compression-method field (9 = deflate64, which
    zipfile cannot read); ``encrypted`` sets every member's "encrypted" flag bit.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("META-INF/container.xml",
                   '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
        z.writestr("score.xml", score_text)
    data = bytearray(buf.getvalue())
    # (signature, offset of the flag bits, offset of the compression method) per header kind.
    for signature, flag_at, method_at in ((b"PK\x03\x04", 6, 8), (b"PK\x01\x02", 8, 10)):
        start = data.find(signature)
        while start != -1:
            if method is not None:
                struct.pack_into("<H", data, start + method_at, method)
            if encrypted:
                flags = struct.unpack_from("<H", data, start + flag_at)[0]
                struct.pack_into("<H", data, start + flag_at, flags | 1)
            start = data.find(signature, start + 4)
    return bytes(data)


TWO_PART_SCORE = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise>
  <part-list>
    <score-part id="P1"><part-name>Melody</part-name></score-part>
    <score-part id="P2"><part-name>Bass</part-name></score-part>
  </part-list>
  <part id="P1"><measure number="1"><attributes><divisions>1</divisions>
    <clef><sign>G</sign><line>2</line></clef></attributes>{p1}</measure></part>
  <part id="P2"><measure number="1"><attributes><divisions>1</divisions>
    <clef><sign>G</sign><line>2</line></clef></attributes>{p2}</measure></part>
</score-partwise>"""
