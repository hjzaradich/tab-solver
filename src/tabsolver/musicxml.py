"""MusicXML reading and tab writing.

Reading turns one part of a score-partwise file into a ``Score``: parsing (plain
XML or zipped .mxl), timing, tie merging and the octave/transpose adjustment to
sounding pitch. Writing (``write_tab``) copies a file with <string>/<fret> added.
It knows nothing about how strings and frets are chosen. Times are quarter notes
(``Fraction``), pitches are sounding MIDI numbers.

Every way a file can be unreadable raises ``ValueError`` with a short plain
message (callers prefix it with the file name); a missing file stays ``OSError``.
"""
from __future__ import annotations

import re
import zipfile
import zlib
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element

from .score import Note, Score

if TYPE_CHECKING:  # only for the annotation: reading MusicXML must not need the solver
    from .solver import Solution

_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_BAD_MXL = "not a valid compressed MusicXML file"
# A plain decimal or fraction ("2", "1.5", ".5", "3/4"). No exponents: Fraction("1e1000000000")
# would compute a gigantic power, so an untrusted file could hang the reader.
_PLAIN_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:/\d+)?")


def _load_tree(path: Path) -> ET.ElementTree:
    """Parse a .musicxml/.xml file, or the root score of a zipped .mxl, into an ElementTree.

    Comments and processing instructions are dropped by the parser.
    """
    path = Path(path)
    try:
        # A .mxl that is not a zip must fail as a bad .mxl, not as bad XML.
        if path.suffix.lower() == ".mxl" or zipfile.is_zipfile(path):
            return _load_mxl(path)
        return ET.parse(path)
    except ET.ParseError:
        raise ValueError("not valid XML") from None
    except LookupError:
        # The XML declaration names an encoding Python does not know. (KeyError, also a
        # LookupError, cannot get here: _load_mxl already turned it into a ValueError.)
        raise ValueError("the file's text encoding is not supported") from None


def _load_mxl(path: Path) -> ET.ElementTree:
    """The score a zipped .mxl points at through META-INF/container.xml."""
    try:
        with zipfile.ZipFile(path) as z:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = container.find(".//rootfile")
            if rootfile is None or not rootfile.get("full-path"):
                raise ValueError(_BAD_MXL)
            data = z.read(rootfile.get("full-path"))
    # KeyError: a member is missing; zlib.error/EOFError: a damaged member;
    # NotImplementedError: an unsupported compression method (e.g. deflate64);
    # RuntimeError: an encrypted member;
    # ParseError: a broken container.xml (a broken score is reported as bad XML below).
    except (zipfile.BadZipFile, KeyError, zlib.error, EOFError, NotImplementedError,
            RuntimeError, ET.ParseError):
        raise ValueError(_BAD_MXL) from None
    return ET.ElementTree(ET.fromstring(data))


def _text(el: Element, tag: str, default: str | None = None) -> str | None:
    child = el.find(tag)
    return child.text.strip() if child is not None and child.text else default


def _number(text: str | None, message: str) -> Fraction:
    """``text`` as an exact number; ``ValueError(message)`` when missing or not a number.

    Fraction, not int: MusicXML allows decimal durations and divisions. Only plain
    numbers are accepted (see ``_PLAIN_NUMBER``).
    """
    if text is None or not _PLAIN_NUMBER.fullmatch(text):
        raise ValueError(message)
    try:
        return Fraction(text)
    except (TypeError, ValueError, ZeroDivisionError):
        raise ValueError(message) from None


def _duration(el: Element, message: str) -> Fraction:
    """The non-negative <duration> of ``el`` in divisions."""
    value = _number(_text(el, "duration"), message)
    if value < 0:
        raise ValueError(message)
    return value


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
    try:
        alter = float(_text(pitch, "alter", "0"))
        octave = int(_text(pitch, "octave"))
        step = _SEMITONE[_text(pitch, "step")]
    except (TypeError, ValueError, KeyError):
        raise ValueError("a note has no usable pitch") from None
    if not alter.is_integer():
        raise ValueError(f"non-integer <alter> {_text(pitch, 'alter')!r} is not supported")
    return 12 * (octave + 1) + step + int(alter)


def _walk(part_el: Element) -> list[_Pitched]:
    """Resolve the timing of every pitched note of a part, in document order."""
    result: list[_Pitched] = []
    divisions = Fraction(1)
    furthest = Fraction(0)      # furthest cursor reached so far (across voices)
    last_onset = Fraction(0)
    for position, m in enumerate(part_el.findall("measure"), start=1):
        # A measure starts where the longest voice of the previous one ended.
        measure_start = furthest
        cursor = furthest       # where the next non-chord note starts
        number = m.get("number") or str(position)
        for el in m:
            if el.tag == "attributes":
                d = _text(el, "divisions")
                if d:
                    divisions = _number(d, "<divisions> is not a usable number")
                    if divisions <= 0:
                        raise ValueError("<divisions> is not a usable number")
            elif el.tag == "backup":
                cursor -= _duration(el, "a <backup> has no usable duration") / divisions
            elif el.tag == "forward":
                cursor += _duration(el, "a <forward> has no usable duration") / divisions
                furthest = max(furthest, cursor)
            elif el.tag == "note":
                grace = el.find("grace") is not None
                # Grace notes take no time; every other note (and rest) must say how long it is.
                dur = Fraction(0) if grace else (
                    _duration(el, "a note has no usable duration") / divisions)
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
        # Only a note that takes time may claim the next one: two zero-length notes at one
        # onset would otherwise claim each other, form a loop and both vanish from the chains.
        if n.has_tie("start") and not n.grace and n.duration > 0:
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
        try:
            return int(_text(tr, "chromatic", "0")) + 12 * int(_text(tr, "octave-change", "0"))
        except ValueError:
            raise ValueError("a <transpose> has no usable number") from None
    clef = part_el.find(".//clef")
    # A clef-octave-change (e.g. treble 8vb) means the written octaves already sound right.
    if clef is not None and clef.find("clef-octave-change") is not None:
        return 0
    return default_octave_shift * 12


def _score_root(tree: ET.ElementTree) -> Element:
    """The root of a score-partwise document; any other document is a ValueError."""
    root = tree.getroot()
    if root.tag == "score-timewise":
        raise ValueError("score-timewise MusicXML is not supported; export as score-partwise")
    if root.tag != "score-partwise":
        raise ValueError(f"not a MusicXML score (root element <{root.tag}>)")
    return root


def _select_part(root: Element, part: int) -> Element:
    """The ``part``-th (0-based) <part> of a score; the one shared range check."""
    parts = root.findall("part")
    if not 0 <= part < len(parts):
        raise ValueError(f"part {part} out of range; the score has {len(parts)} part(s)")
    return parts[part]


def list_parts(path: Path) -> list[str]:
    """One display name per <part>, in document order.

    The name is the <part-name> of the <score-part> whose id matches the part;
    when that is missing or blank, ``Part N`` (1-based).
    """
    root = _score_root(_load_tree(path))
    names = {sp.get("id"): _text(sp, "part-name") for sp in root.iter("score-part")}
    return [names.get(p.get("id")) or f"Part {i}"
            for i, p in enumerate(root.findall("part"), start=1)]


def to_plain_xml(src: Path, dst: Path) -> None:
    """Copy ``src`` (.mxl or plain XML) to ``dst`` as uncompressed UTF-8 XML with a declaration.

    Like ``write_tab``, the DOCTYPE, comments and processing instructions are dropped.
    """
    _load_tree(src).write(dst, encoding="UTF-8", xml_declaration=True)


def read_score(path: Path, *, part: int = 0, octave_shift: int | None = None,
               default_octave_shift: int = 0) -> Score:
    """Read one part of a MusicXML (.musicxml, .xml or .mxl) file into a Score.

    Rests and unpitched notes are skipped, tied notes are merged (keeping the first
    note's id), and pitches are shifted to sounding pitch (see ``_shift``).
    """
    part_el = _select_part(_score_root(_load_tree(path)), part)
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


def write_tab(src: Path, dst: Path, solution: Solution, *, part: int = 0) -> None:
    """Copy ``src`` to ``dst`` with <string>/<fret> added for every placed note.

    Every <note> of a placed note's tie chain gets the same string and fret (fret is
    relative to the capo). Notes that are not placed lose any <string>/<fret> they had.
    Everything else is left as read. ``src`` may be .mxl; ``dst`` is always plain UTF-8
    XML with an XML declaration. The source's DOCTYPE, comments and processing
    instructions are not preserved (ElementTree drops them when parsing).
    """
    tree = _load_tree(src)
    part_el = _select_part(_score_root(tree), part)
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
