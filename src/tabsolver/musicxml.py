"""MusicXML reader: turns one part of a score-partwise file into a ``Score``.

Responsible only for parsing (plain XML or zipped .mxl), timing, tie merging and
the octave/transpose adjustment to sounding pitch. It knows nothing about strings
or frets. Times are quarter notes (``Fraction``), pitches are sounding MIDI numbers.
"""
from __future__ import annotations

import zipfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element

from .score import Note, Score

_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _load_tree(path: Path) -> ET.ElementTree:
    """Parse a .musicxml/.xml file, or the root score of a zipped .mxl, into an ElementTree."""
    path = Path(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = container.find(".//rootfile")
            if rootfile is None or not rootfile.get("full-path"):
                raise ValueError("mxl container.xml has no rootfile")
            return ET.ElementTree(ET.fromstring(z.read(rootfile.get("full-path"))))
    return ET.parse(path)


def _text(el: Element, tag: str, default: str | None = None) -> str | None:
    child = el.find(tag)
    return child.text.strip() if child is not None and child.text else default


@dataclass
class _Pitched:
    """A pitched note with its resolved timing (before tie merging and transposition)."""
    index: int          # position among the part's pitched notes, in document order
    element: Element
    pitch: int          # written MIDI number (C4 = 60), before any shift
    onset: Fraction
    duration: Fraction
    measure: str
    beat: Fraction
    grace: bool

    def has_tie(self, kind: str) -> bool:
        return any(t.get("type") == kind for t in self.element.findall("tie"))


def _written_pitch(note_el: Element) -> int:
    pitch = note_el.find("pitch")
    alter_text = _text(pitch, "alter", "0")
    alter = float(alter_text)
    if not alter.is_integer():
        raise ValueError(f"non-integer <alter> {alter_text!r} is not supported")
    return (12 * (int(_text(pitch, "octave")) + 1) + _SEMITONE[_text(pitch, "step")]
            + int(alter))


def _walk(part_el: Element) -> list[_Pitched]:
    """Resolve the timing of every pitched note of a part, in document order."""
    result: list[_Pitched] = []
    divisions = Fraction(1)
    measure_start = Fraction(0)
    cursor = Fraction(0)        # where the next non-chord note starts
    furthest = Fraction(0)      # furthest cursor reached in this measure (across voices)
    last_onset = Fraction(0)
    for m in part_el.findall("measure"):
        measure_start = furthest
        cursor = furthest
        number = m.get("number", "1")
        for el in m:
            if el.tag == "attributes":
                d = _text(el, "divisions")
                if d:
                    divisions = Fraction(int(d))
            elif el.tag == "backup":
                cursor -= Fraction(int(_text(el, "duration"))) / divisions
            elif el.tag == "forward":
                cursor += Fraction(int(_text(el, "duration"))) / divisions
                furthest = max(furthest, cursor)
            elif el.tag == "note":
                grace = el.find("grace") is not None
                dur_text = _text(el, "duration")
                dur = Fraction(int(dur_text)) / divisions if dur_text and not grace else Fraction(0)
                # A chord note shares the previous note's start and does not advance time.
                onset = last_onset if el.find("chord") is not None else cursor
                last_onset = onset
                if el.find("chord") is None and not grace:
                    cursor += dur
                    furthest = max(furthest, cursor)
                if el.find("pitch") is None:    # rest or unpitched
                    continue
                result.append(_Pitched(len(result), el, _written_pitch(el), onset, dur,
                                       number, onset - measure_start + 1, grace))
        furthest = max(furthest, cursor)
    return result


def _chains(notes: list[_Pitched]) -> list[list[_Pitched]]:
    """Group notes into tie chains, ordered by the index of each chain's first note."""
    stops: dict[tuple[int, Fraction], list[_Pitched]] = {}
    for n in notes:
        if n.has_tie("stop") and not n.grace:
            stops.setdefault((n.pitch, n.onset), []).append(n)
    nxt: dict[int, _Pitched] = {}
    claimed: set[int] = set()
    for n in notes:
        if n.has_tie("start") and not n.grace:
            for cand in stops.get((n.pitch, n.onset + n.duration), []):
                if cand.index not in claimed and cand.index != n.index:
                    nxt[n.index] = cand
                    claimed.add(cand.index)
                    break
    chains = []
    for n in notes:
        if n.index in claimed:
            continue
        chain = [n]
        while chain[-1].index in nxt:
            chain.append(nxt[chain[-1].index])
        chains.append(chain)
    return chains


def _tie_chains(part_el: Element) -> list[list[Element]]:
    """Pitched <note> elements of a part grouped into tie chains (a lone note is a chain of one).

    Every pitched note appears exactly once; chains are ordered by the id (index among
    the part's pitched notes) of their first element. Ties match by pitch and exact timing,
    across voices and barlines.
    """
    return [[n.element for n in chain] for chain in _chains(_walk(part_el))]


def _shift(part_el: Element, octave_shift: int | None, default_octave_shift: int) -> int:
    """Semitones to add to written pitches; first matching rule wins."""
    if octave_shift is not None:
        return octave_shift * 12
    tr = part_el.find(".//transpose")
    if tr is not None:
        return int(_text(tr, "chromatic", "0")) + 12 * int(_text(tr, "octave-change", "0"))
    clef = part_el.find(".//clef")
    # A clef-octave-change (e.g. treble 8vb) means the written octaves already sound right.
    if clef is not None and clef.find("clef-octave-change") is not None:
        return 0
    return default_octave_shift * 12


def read_score(path: Path, *, part: int = 0, octave_shift: int | None = None,
               default_octave_shift: int = 0) -> Score:
    """Read one part of a MusicXML (.musicxml, .xml or .mxl) file into a Score.

    Rests and unpitched notes are skipped, tied notes are merged (keeping the first
    note's id), and pitches are shifted to sounding pitch (see ``_shift``).
    """
    root = _load_tree(path).getroot()
    if root.tag == "score-timewise":
        raise ValueError("score-timewise MusicXML is not supported; export as score-partwise")
    if root.tag != "score-partwise":
        raise ValueError(f"not a MusicXML score (root element <{root.tag}>)")
    parts = root.findall("part")
    if not 0 <= part < len(parts):
        raise ValueError(f"part {part} out of range; the score has {len(parts)} part(s)")
    part_el = parts[part]
    shift = _shift(part_el, octave_shift, default_octave_shift)
    notes = []
    for chain in _chains(_walk(part_el)):
        first = chain[0]
        notes.append(Note(id=first.index, pitch=first.pitch + shift, onset=first.onset,
                          duration=sum((c.duration for c in chain), Fraction(0)),
                          measure=first.measure, beat=first.beat, grace=first.grace))
    return Score.of(notes)


def _clear_tab(note_el: Element) -> None:
    """Remove <string>/<fret> from a note, then any <technical>/<notations> left empty by that."""
    for nt in note_el.findall("notations"):
        for tech in nt.findall("technical"):
            for tag in ("string", "fret"):
                for child in tech.findall(tag):
                    tech.remove(child)
            if len(tech) == 0:
                nt.remove(tech)
        if len(nt) == 0:
            note_el.remove(nt)


def _set_tab(note_el: Element, string: int, fret: int) -> None:
    """Give a note exactly one <string> and one <fret>, creating <notations>/<technical> if needed."""
    _clear_tab(note_el)
    notations = note_el.find("notations")
    if notations is None:
        notations = ET.Element("notations")
        # Schema order: notations comes before lyric/play/listen; otherwise it goes last.
        position = next((i for i, c in enumerate(note_el) if c.tag in ("lyric", "play", "listen")),
                        len(note_el))
        note_el.insert(position, notations)
    technical = notations.find("technical")
    if technical is None:
        technical = ET.SubElement(notations, "technical")
    # string first, then fret: deterministic; notation programs accept either order.
    ET.SubElement(technical, "string").text = str(string)
    ET.SubElement(technical, "fret").text = str(fret)


def write_tab(src: Path, dst: Path, solution, *, part: int = 0) -> None:
    """Copy ``src`` to ``dst`` with <string>/<fret> added for every placed note.

    Every <note> of a placed note's tie chain gets the same string and fret (fret is
    relative to the capo). Notes that are not placed lose any <string>/<fret> they had.
    Everything else is left as read. ``src`` may be .mxl; ``dst`` is always plain UTF-8
    XML with an XML declaration. A DOCTYPE in the source is not preserved (ElementTree
    drops it). ``solution`` is a ``solver.Solution``.
    """
    tree = _load_tree(src)
    parts = tree.getroot().findall("part")
    if not 0 <= part < len(parts):
        raise ValueError(f"part {part} out of range; the score has {len(parts)} part(s)")
    part_el = parts[part]
    # A note's id is its index among the part's pitched notes in document order.
    index = {id(el): i for i, el in enumerate(e for e in part_el.iter("note")
                                              if e.find("pitch") is not None)}
    for chain in _tie_chains(part_el):
        placement = solution.placements.get(index[id(chain[0])])
        for note_el in chain:
            if placement is None:
                _clear_tab(note_el)
            else:
                _set_tab(note_el, placement.string, placement.fret)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
