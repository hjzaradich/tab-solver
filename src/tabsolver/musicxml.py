"""MusicXML reading and tab writing.

Reading turns one part of a score-partwise file into a ``Score``: parsing (plain
XML or zipped .mxl), timing, tie merging and the octave/transpose adjustment to
sounding pitch. ``read_notation`` reads the same part as printed (written spelling,
note values, rests, key/time/clef per measure) for redrawing the sheet music; it
shares the timing walk and the tie-chain ids with ``read_score``; ``read_part``
walks a part once for both. Loading folds a linked tab staff (the notes written again on
a TAB staff below them) into the notes, so every reader sees each note once. Writing
(``write_tab``) copies a file with such a tab staff added, which loading folds back in.
It knows nothing about how strings and frets are chosen. Times are quarter notes
(``Fraction``), pitches are sounding MIDI numbers.

Every way a file can be unreadable raises ``ValueError`` with a short plain
message (callers prefix it with the file name); a missing file stays ``OSError``.
"""
from __future__ import annotations

import re
import zipfile
import zlib
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element

from .pitch import pitch_letter
from .score import Note, Score

if TYPE_CHECKING:  # only for the annotation: reading MusicXML must not need the solver
    from .instrument import Instrument
    from .solver import Solution

_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_BAD_MXL = "not a valid compressed MusicXML file"
# A plain decimal or fraction ("2", "1.5", ".5", "3/4"). No exponents: Fraction("1e1000000000")
# would compute a gigantic power, so an untrusted file could hang the reader.
_PLAIN_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:/\d+)?")


def _load_tree(path: Path) -> ET.ElementTree:
    """Parse a .musicxml/.xml file, or the root score of a zipped .mxl, into an ElementTree.

    Comments and processing instructions are dropped by the parser. A linked tab staff
    is folded into the notes (see ``_fold_tab_staves``).
    """
    return _load(path)[0]


def _load(path: Path) -> tuple[ET.ElementTree, frozenset[int]]:
    """``_load_tree``, and the indexes of the parts whose tab staff was folded away."""
    tree = _parse(path)
    root = tree.getroot()
    folded = _fold_tab_staves(root) if root.tag == "score-partwise" else frozenset()
    return tree, folded


def _parse(path: Path) -> ET.ElementTree:
    """The file as parsed, nothing changed; errors as ``_load_tree``."""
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
    if text.isascii() and text.isdigit():
        return Fraction(int(text))  # the common case; parsing the text as a Fraction is slower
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
    measure_index: int = 0  # 0-based position of its <measure> in the part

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


@dataclass
class _Rest:
    """A <rest> with its resolved timing; ``measure_index`` is the 0-based measure position."""
    element: Element
    onset: Fraction
    duration: Fraction
    measure: str
    beat: Fraction
    measure_index: int


@dataclass
class _Measure:
    """One <measure> as walked: where it starts, how long it is, and its <attributes>."""
    element: Element
    number: str
    onset: Fraction
    length: Fraction
    attributes: list[Element]


@dataclass
class _Walked:
    """Everything one timing walk of a part finds; shared by ``read_score`` and ``read_notation``."""
    pitched: list[_Pitched]
    rests: list[_Rest]
    measures: list[_Measure]


def _walk(part_el: Element) -> list[_Pitched]:
    """Resolve the timing of every pitched note of a part, in document order."""
    return _walk_part(part_el).pitched


def _walk_part(part_el: Element) -> _Walked:
    """Resolve the timing of every note and rest of a part, and where each measure starts."""
    result: list[_Pitched] = []
    rests: list[_Rest] = []
    measures: list[_Measure] = []
    divisions = Fraction(1)
    furthest = Fraction(0)      # furthest cursor reached so far (across voices)
    last_onset = Fraction(0)
    for position, m in enumerate(part_el.findall("measure"), start=1):
        # A measure starts where the longest voice of the previous one ended.
        measure_start = furthest
        cursor = furthest       # where the next non-chord note starts
        number = m.get("number") or str(position)
        attributes: list[Element] = []
        for el in m:
            if el.tag == "attributes":
                attributes.append(el)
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
                chord = el.find("chord") is not None
                onset = last_onset if chord else cursor
                last_onset = onset
                if not chord and not grace:
                    cursor += dur
                    furthest = max(furthest, cursor)
                if el.find("pitch") is None:    # rest or unpitched
                    if el.find("rest") is not None:
                        rests.append(_Rest(el, onset, dur, number, onset - measure_start + 1,
                                           len(measures)))
                    continue
                result.append(_Pitched(len(result), el, _written_pitch(el), onset, dur,
                                       number, onset - measure_start + 1, grace, len(measures)))
        measures.append(_Measure(m, number, measure_start, furthest - measure_start, attributes))
    return _Walked(result, rests, measures)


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


def _declared_shift(part_el: Element) -> int | None:
    """Semitones the part itself says its written pitches are shifted by; None when it says nothing.

    Its first <transpose> says it; failing that, a first clef with a clef-octave-change
    (e.g. treble 8vb) says the written octaves already sound right (0).
    """
    tr = part_el.find(".//transpose")
    if tr is not None:
        try:
            return int(_text(tr, "chromatic", "0")) + 12 * int(_text(tr, "octave-change", "0"))
        except ValueError:
            raise ValueError("a <transpose> has no usable number") from None
    clef = part_el.find(".//clef")
    if clef is not None and clef.find("clef-octave-change") is not None:
        return 0
    return None


def _shift(part_el: Element, octave_shift: int | None, default_octave_shift: int) -> int:
    """Semitones to add to written pitches: the player's octave, else what the part says, else the default."""
    if octave_shift is not None:
        return octave_shift * 12
    declared = _declared_shift(part_el)
    return default_octave_shift * 12 if declared is None else declared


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


def to_plain_xml(src: Path, dst: Path) -> frozenset[int]:
    """Copy ``src`` (.mxl or plain XML) to ``dst`` as uncompressed UTF-8 XML with a declaration.

    Like ``write_tab``, the DOCTYPE, comments and processing instructions are dropped. A
    linked tab staff is folded into the notes (see ``_fold_tab_staves``). Returns the
    indexes (0-based, as ``read_score``'s ``part``) of the parts that were folded; empty
    when none was. WHY per part: only a folded part's note ids change.
    """
    tree, folded = _load(src)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    return folded


def strip_tab(src: Path, dst: Path) -> None:
    """Copy ``src`` to ``dst`` as plain XML (like ``to_plain_xml``) with no string or fret numbers.

    WHY: MuseScore draws a <string> on an ordinary staff as a circled number on the note
    and throws the <fret> away, so the copy it is handed must not carry them.
    """
    tree, _ = _load(src)
    for note_el in tree.getroot().iter("note"):
        _clear_tab(note_el)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)


class PartReading:
    """One part of a file, parsed and walked once; both readings come from the same walk.

    ``read_part`` makes one; ``score()`` is what ``read_score`` returns and ``notation()``
    what ``read_notation`` returns. WHY: opening a piece needs both, and the timing walk
    is most of the cost of each.
    """

    def __init__(self, part_el: Element) -> None:
        self._part_el = part_el
        self._walked = _walk_part(part_el)
        self._chains = _chains(self._walked.pitched)

    @property
    def transposed(self) -> bool:
        """True when the part has a <transpose>.

        WHY: such a part says itself which octave its notes sound in, so a change of clef
        (treble or treble 8vb) does not change it; without one the clef can decide it.
        """
        return self._part_el.find(".//transpose") is not None

    def score(self, *, octave_shift: int | None = None, default_octave_shift: int = 0) -> Score:
        """The part as a ``Score`` (see ``read_score``)."""
        shift = _shift(self._part_el, octave_shift, default_octave_shift)
        notes = []
        for chain in self._chains:
            first = chain[0]
            notes.append(Note(id=first.index, pitch=first.pitch + shift, onset=first.onset,
                              duration=sum((c.duration for c in chain), Fraction(0)),
                              measure=first.measure, beat=first.beat, grace=first.grace))
        return Score.of(notes)

    def notation(self) -> Notation:
        """The part as printed (see ``read_notation``)."""
        return _notation_of(self._part_el, self._walked, self._chains)


def read_part(path: Path, *, part: int = 0) -> PartReading:
    """Parse ``path`` and walk its ``part``-th part once; errors as ``read_score``."""
    return PartReading(_select_part(_score_root(_load_tree(path)), part))


def read_score(path: Path, *, part: int = 0, octave_shift: int | None = None,
               default_octave_shift: int = 0) -> Score:
    """Read one part of a MusicXML (.musicxml, .xml or .mxl) file into a Score.

    Rests and unpitched notes are skipped, tied notes are merged (keeping the first
    note's id), and pitches are shifted to sounding pitch (see ``_shift``).
    """
    return read_part(path, part=part).score(octave_shift=octave_shift,
                                            default_octave_shift=default_octave_shift)


# --- The part as printed (for drawing it, not for solving) ---

@dataclass(frozen=True)
class WrittenNote:
    """One pitched <note> element as printed: written spelling and octave, note value, stem."""
    note_id: int              # id of the Note it belongs to (a tie chain's segments share the first id)
    onset: Fraction           # quarter notes from the start, same clock as Note.onset
    duration: Fraction        # this element's own duration (0 for a grace note)
    measure: str
    beat: Fraction
    step: str                 # "A".."G" as written
    alter: int                # as written
    octave: int               # as written
    kind: str                 # "whole" | "half" | "quarter" | "eighth" | "16th" | "32nd" | "64th"
    dots: int
    voice: str                # "" when the file gives none
    staff: int                # 1 when the file gives none
    stem: str | None          # "up" | "down" | None when the file does not say
    accidental: str | None    # printed <accidental>: "sharp", "flat", "natural", "double-sharp", "double-flat"
    grace: bool
    tie_start: bool           # a tie leaves this element
    tie_stop: bool            # a tie arrives at this element
    # 0-based position of the <measure> it was read in. WHY not derived from the onset: a
    # grace note at the end of a bar has the next bar's start as its onset.
    measure_index: int = 0


@dataclass(frozen=True)
class WrittenRest:
    """One printed <rest>."""
    onset: Fraction
    duration: Fraction
    measure: str
    beat: Fraction
    kind: str                 # as WrittenNote.kind; "whole" for a whole-measure rest
    dots: int
    voice: str
    staff: int
    whole_measure: bool
    measure_index: int = 0    # 0-based position of the <measure> it was read in


@dataclass(frozen=True)
class WrittenMeasure:
    """One <measure>: where it starts, how long it is, and the signatures that appear in it."""
    number: str
    onset: Fraction                     # where the measure starts
    length: Fraction                    # furthest cursor minus start
    key: int | None                     # <key><fifths> of staff 1 (or unnumbered) appearing here
    time: tuple[int, int] | None        # <time> beats / beat-type appearing here
    clef: tuple[str, int, int] | None   # (sign, line, octave_change) of staff 1 appearing here


@dataclass(frozen=True)
class Notation:
    """One part as printed. Nothing here is shifted to sounding pitch."""
    notes: tuple[WrittenNote, ...]      # document order
    rests: tuple[WrittenRest, ...]      # document order
    measures: tuple[WrittenMeasure, ...]
    has_printed_accidentals: bool       # any <accidental> element in the part


# Note values from longest to shortest, with their length in quarter notes.
_KINDS = (("whole", Fraction(4)), ("half", Fraction(2)), ("quarter", Fraction(1)),
          ("eighth", Fraction(1, 2)), ("16th", Fraction(1, 4)), ("32nd", Fraction(1, 8)),
          ("64th", Fraction(1, 16)))
_KIND_NAMES = frozenset(name for name, _ in _KINDS)
# <accidental> texts we can draw; MusicXML spells the double flat "flat-flat".
_ACCIDENTALS = {"sharp": "sharp", "flat": "flat", "natural": "natural",
                "double-sharp": "double-sharp", "sharp-sharp": "double-sharp",
                "flat-flat": "double-flat", "double-flat": "double-flat"}
_USUAL_CLEF_LINE = {"G": 2, "F": 4, "C": 3}


def _kind_of_duration(quarters: Fraction) -> tuple[str, int]:
    """(kind, dots) for a length in quarters, for notes and rests without a usable <type>.

    Exact values and their one- or two-dot forms are recognised; anything else gets the
    nearest value that is not longer, without dots (and the shortest value below that).
    """
    for name, length in _KINDS:
        if quarters == length:
            return name, 0
        if quarters == length * Fraction(3, 2):
            return name, 1
        if quarters == length * Fraction(7, 4):
            return name, 2
    for name, length in _KINDS:
        if length <= quarters:
            return name, 0
    return _KINDS[-1][0], 0


def _kind_and_dots(el: Element, quarters: Fraction, grace: bool) -> tuple[str, int]:
    """The note value of a <note> (or rest) from <type> and <dot>, else from its length."""
    kind = _text(el, "type")
    if kind in _KIND_NAMES:
        return kind, len(el.findall("dot"))
    if grace:
        return "eighth", 0
    return _kind_of_duration(quarters)


def _plain_int(text: str | None) -> int | None:
    """``text`` as a plain ASCII decimal number (surrounding space allowed); None otherwise.

    WHY not isdigit(): "²" passes it, and int() then raises a message no player can read.
    """
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdecimal() else None


def _staff(el: Element) -> int:
    """The <staff> of a note or other element; 1 when it has none or it is not a plain number."""
    number = _plain_int(_text(el, "staff"))
    return 1 if number is None else number


def _staff_one(el: Element) -> bool:
    """True for a <key>/<clef>/<time> that belongs to staff 1 (or to every staff)."""
    return el.get("number") in (None, "1")


def _measure_signatures(attributes: list[Element]) -> tuple[int | None, tuple[int, int] | None,
                                                            tuple[str, int, int] | None]:
    """(key, time, clef) of staff 1 appearing in a measure's <attributes>; the first of each wins."""
    key = time = clef = None
    for attrs in attributes:
        for el in attrs:
            if el.tag == "key" and key is None and _staff_one(el):
                fifths = _text(el, "fifths")
                if fifths is not None and re.fullmatch(r"[+-]?\d+", fifths):
                    key = int(fifths)
            elif el.tag == "time" and time is None and _staff_one(el):
                beats, beat_type = _text(el, "beats"), _text(el, "beat-type")
                # Only a plain number over a plain number can be drawn; "3+2" and the like cannot.
                if beats and beat_type and beats.isdigit() and beat_type.isdigit():
                    time = (int(beats), int(beat_type))
            elif el.tag == "clef" and clef is None and _staff_one(el):
                sign = (_text(el, "sign") or "").upper()
                line = _text(el, "line")
                change = _text(el, "clef-octave-change")
                clef = (sign,
                        int(line) if line and line.isdigit() else _USUAL_CLEF_LINE.get(sign, 2),
                        int(change) if change and re.fullmatch(r"[+-]?\d+", change) else 0)
    return key, time, clef


def _voice_counts(walked: _Walked) -> dict[tuple[int, str], int]:
    """Per (measure index, voice): how many notes and rests that voice has in the measure."""
    counts: dict[tuple[int, str], int] = {}
    for item in [*walked.pitched, *walked.rests]:
        key = (item.measure_index, _text(item.element, "voice", ""))
        counts[key] = counts.get(key, 0) + 1
    return counts


def read_notation(path: Path, *, part: int = 0) -> Notation:
    """Read one part of a MusicXML file as printed, for drawing the sheet music.

    Same file handling, errors (``ValueError``) and timing as ``read_score``; every pitched
    note's ``note_id`` is the id ``read_score`` gives its Note (a tie chain's segments all
    carry the first one's id). Pitches are left as written: no octave shift or transposition.
    Rests with ``print-object="no"`` are left out, since they are not printed.
    """
    return read_part(path, part=part).notation()


def _notation_of(part_el: Element, walked: _Walked, chains: list[list[_Pitched]]) -> Notation:
    """The ``Notation`` of a walked part (see ``read_notation``)."""
    chain_of = {n.index: chain[0].index for chain in chains for n in chain}

    notes = []
    for p in walked.pitched:
        el = p.element
        pitch = el.find("pitch")
        stem = _text(el, "stem")
        accidental = _text(el, "accidental")
        kind, dots = _kind_and_dots(el, p.duration, p.grace)
        notes.append(WrittenNote(
            note_id=chain_of[p.index], onset=p.onset, duration=p.duration, measure=p.measure,
            beat=p.beat, step=_text(pitch, "step"), alter=int(float(_text(pitch, "alter", "0"))),
            octave=int(_text(pitch, "octave")), kind=kind, dots=dots,
            voice=_text(el, "voice", ""), staff=_staff(el),
            stem=stem if stem in ("up", "down") else None,
            accidental=_ACCIDENTALS.get(accidental) if accidental else None,
            grace=p.grace, tie_start=p.has_tie("start"), tie_stop=p.has_tie("stop"),
            measure_index=p.measure_index))

    counts = _voice_counts(walked)
    rests = []
    for rest in walked.rests:
        el = rest.element
        if el.get("print-object") == "no":
            continue
        length = walked.measures[rest.measure_index].length
        voice = _text(el, "voice", "")
        # A bar-long rest alone in its voice is the whole-bar rest, whatever its written value.
        whole = (el.find("rest").get("measure") == "yes"
                 or (rest.duration == length > 0 and counts[(rest.measure_index, voice)] == 1))
        kind, dots = ("whole", 0) if whole else _kind_and_dots(el, rest.duration, False)
        rests.append(WrittenRest(rest.onset, rest.duration, rest.measure, rest.beat, kind, dots,
                                 voice, _staff(el), whole, rest.measure_index))

    measures = tuple(WrittenMeasure(m.number, m.onset, m.length, *_measure_signatures(m.attributes))
                     for m in walked.measures)
    printed = any(True for _ in part_el.iter("accidental"))
    return Notation(tuple(notes), tuple(rests), measures, printed)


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


def _tab_number(note_el: Element, tag: str) -> int | None:
    """The first <string> or <fret> under notations/technical as a plain non-negative integer."""
    el = note_el.find(f"notations/technical/{tag}")
    return _plain_int(el.text) if el is not None else None


# --- A linked tab staff: the notes written a second time on a TAB staff below them ---

def _fold_tab_staves(root: Element) -> frozenset[int]:
    """Fold each part's linked tab staff into its notes; the indexes of the folded parts.

    A part's index is its position among the root's <part> elements, as ``_select_part``
    counts them.

    MuseScore and TuxGuitar write a guitar part as notation with the same notes again on a
    TAB staff below it. Read as it is, every note would count twice. Per part, all or
    nothing (see ``_folded_part``): the tab staff's notes, rests, directions, clef and staff
    details go, and each tab note's string and fret move to its partner, the staying note
    with the same start, written pitch and grace flag. A part that does not fold exactly is
    left as it was, so no note is ever dropped or moved by this.
    """
    folded: set[int] = set()
    parts = 0
    for i, part_el in enumerate(list(root)):
        if part_el.tag != "part":
            continue
        new = _folded_part(part_el)
        if new is not None:
            root[i] = new
            folded.add(parts)
        parts += 1
    return frozenset(folded)


def _staff_number(text: str | None) -> int | None:
    """A staff ``number`` attribute as an integer; None when it is not a plain one."""
    return _plain_int(text)


def _folded_part(part_el: Element) -> Element | None:
    """A folded copy of ``part_el``, or None when the part is to be left as it is.

    The work is done on a copy, so a fold that stops half way leaves the file untouched.
    """
    # 1. A staff's clef is its first <clef>; it is a tab staff when that clef's sign is TAB.
    first_sign: dict[int, str | None] = {}
    for clef in part_el.iterfind("measure/attributes/clef"):
        number = _staff_number(clef.get("number", "1"))
        if number is None:
            return None
        first_sign.setdefault(number, _text(clef, "sign"))
    tab = {number for number, sign in first_sign.items() if sign == "TAB"}
    if not tab:
        return None
    # 2. Notes on other staves, and every tab staff below every other staff. A tab-only part
    # is ordinary music; a tab staff above the notation is not handled.
    others = {number for number in first_sign if number not in tab}
    notated = {_staff(el) for el in part_el.iter("note") if el.find("pitch") is not None} - tab
    if not notated or min(tab) <= max(others | notated):
        return None
    copy = deepcopy(part_el)
    # 3. A part that cannot be timed is left for the reader, which reports the same error.
    try:
        before = _walk_part(copy)
        shift = _shift(copy, None, 0)
    except ValueError:
        return None
    # 4. Each tab note pairs with the first unpaired staying note of the same start, written
    # pitch and grace flag, in file order. WHY: a tab note with no partner means the tab
    # staff is not a plain copy, and removing it would drop a note.
    staying = [p for p in before.pitched if _staff(p.element) not in tab]
    waiting: dict[tuple[Fraction, int, bool], list[_Pitched]] = {}
    for p in staying:
        waiting.setdefault((p.onset, p.pitch, p.grace), []).append(p)
    pairs: list[tuple[Element, Element]] = []
    for p in before.pitched:
        if _staff(p.element) in tab:
            queue = waiting.get((p.onset, p.pitch, p.grace))
            if not queue:
                return None
            pairs.append((p.element, queue.pop(0).element))
    # 5. Remove everything on the tab staves, the <backup> left dangling at the end of each
    # measure, and the tab staves' attributes.
    for measure in copy.findall("measure"):
        for child in list(measure):
            if child.tag == "attributes":
                _drop_tab_attributes(child, tab, min(tab) - 1)
            elif child.find("staff") is not None and _staff(child) in tab:
                measure.remove(child)
        _drop_trailing_backups(measure)
    # 6. Nothing that stays moves or changes: every staying note and rest keeps its start,
    # every measure its start and length, and the part its pitch shift. WHY: tab written in
    # the middle of a bar would hold the bar's timing together (a staying note or rest after
    # it would move), and a <transpose> numbered for the tab staff may be the part's first,
    # which sets the octave every note is read in.
    try:
        after = _walk_part(copy)
        same_shift = _shift(copy, None, 0) == shift
    except ValueError:
        return None
    staying_rests = [r for r in before.rests if _staff(r.element) not in tab]
    if (not same_shift
            or [(p.element, p.onset) for p in after.pitched] != [(p.element, p.onset) for p in staying]
            or [(r.element, r.onset) for r in after.rests] != [(r.element, r.onset) for r in staying_rests]
            or [(m.onset, m.length) for m in after.measures]
            != [(m.onset, m.length) for m in before.measures]):
        return None
    # 7. The file's own string and fret move onto the note, unless it carries its own.
    for tab_el, partner in pairs:
        string, fret = _tab_number(tab_el, "string"), _tab_number(tab_el, "fret")
        own = _tab_number(partner, "string") is not None and _tab_number(partner, "fret") is not None
        if string is not None and fret is not None and not own:
            _set_tab(partner, string, fret)
    return copy


def _drop_tab_attributes(attributes: Element, tab: set[int], left: int) -> None:
    """Remove the tab staves' clef, staff details and the like; ``left`` staves remain."""
    for el in list(attributes):
        if _staff_number(el.get("number")) in tab:
            attributes.remove(el)
    staves = attributes.find("staves")
    if staves is not None:
        if left == 1:
            attributes.remove(staves)
        else:
            staves.text = str(left)


def _drop_trailing_backups(measure: Element) -> None:
    """Remove the <backup> elements at the end of a measure.

    WHY barlines are passed over: a closing <barline> comes after the last staff, and it
    takes no time, so a backup in front of it changes nothing either.
    """
    children = list(measure)
    end = len(children)
    while end and children[end - 1].tag in ("backup", "barline"):
        end -= 1
    for child in children[end:]:
        if child.tag == "backup":
            measure.remove(child)


def read_tab(path: Path, *, part: int = 0) -> dict[int, tuple[int, int]]:
    """The string and fret numbers a file already carries: note id -> ``(string, fret)``.

    Only a note whose first element has both a usable <string> and a usable <fret>
    (plain non-negative whole numbers) gets an entry. A tied note has one entry,
    under its first note's id. ``path`` may be .mxl.
    """
    part_el = _select_part(_score_root(_load_tree(path)), part)
    found: dict[int, tuple[int, int]] = {}
    for chain in _chains(_walk(part_el)):
        first = chain[0]
        string, fret = _tab_number(first.element, "string"), _tab_number(first.element, "fret")
        if string is not None and fret is not None:
            found[first.index] = (string, fret)
    return found


def write_tab(src: Path, dst: Path, solution: Solution, inst: Instrument, *, part: int = 0,
              octave_shift: int | None = None) -> None:
    """Copy ``src`` to ``dst`` with a TAB staff added below the chosen part's notation.

    The part gets one more staff, tuned like ``inst`` (each string with the capo), on which
    every placed note is written again with its string and fret (fret relative to the
    capo); every <note> of a placed tie chain gets the same numbers. Notes on the other
    staves carry no string or fret. A note that is not placed is left off the tab staff (a
    rest of its length when nothing else sounds with it). A part that is already tab after
    loading gets the numbers on its own notes instead, with no staff added. The part also
    says the octave the solver read it in (``octave_shift`` as given to ``read_score``).
    Other parts are left as read. The result reads back, folded, as the same score with
    the solution as its tab.

    ``src`` may be .mxl; ``dst`` is always plain UTF-8 XML with an XML declaration. The
    source's DOCTYPE, comments and processing instructions are not preserved (ElementTree
    drops them when parsing). A bar whose time unit changes after its first note is a
    ``ValueError``.
    """
    tree = _load_tree(src)
    part_el = _select_part(_score_root(tree), part)
    used = _shift(part_el, octave_shift, inst.written_octave_shift)
    try:
        declared = _declared_shift(part_el)
    except ValueError:  # an unreadable <transpose> the player's octave overrode: it is replaced
        declared = None
    tab_of = _placed_tab(part_el, solution)
    if any(_text(clef, "sign") == "TAB" for clef in part_el.iter("clef")):
        for note_el in part_el.iter("note"):
            if note_el.find("pitch") is not None:
                if id(note_el) in tab_of:
                    _set_tab(note_el, *tab_of[id(note_el)])
                else:
                    _clear_tab(note_el)
    elif part_el.find("measure") is not None:
        _add_tab_staff(part_el, tab_of, inst)
    # WHY: the frets are for the octave the solver read. A program reading the notes an
    # octave away would see frets that contradict them, and this app would read its own
    # export an octave off when the player chose the octave by hand.
    if declared != used and part_el.find("measure") is not None:
        for attributes in part_el.iter("attributes"):
            for tr in attributes.findall("transpose"):
                attributes.remove(tr)
        transpose = ET.Element("transpose")
        ET.SubElement(transpose, "chromatic").text = "0"
        ET.SubElement(transpose, "octave-change").text = str(used // 12)
        _insert_in_order(_first_attributes(part_el), transpose, _ATTRIBUTES_ORDER)
    tree.write(dst, encoding="UTF-8", xml_declaration=True)


# --- Writing the tab staff ---

# Children of <attributes>, <note> and <forward> in schema order.
_ATTRIBUTES_ORDER = ("footnote", "level", "divisions", "key", "time", "staves", "part-symbol",
                     "instruments", "clef", "staff-details", "transpose", "for-part", "directive",
                     "measure-style")
_NOTE_ORDER = ("grace", "cue", "chord", "pitch", "unpitched", "rest", "duration", "tie",
               "instrument", "footnote", "level", "voice", "type", "dot", "accidental",
               "time-modification", "stem", "notehead", "notehead-text", "staff", "beam",
               "notations", "lyric", "play", "listen")
_FORWARD_ORDER = ("duration", "footnote", "level", "voice", "staff")
# What a tab staff copy of a note does without: it is drawn as a fret number.
_NOT_ON_TAB = ("stem", "beam", "notehead", "accidental", "lyric")
_TAB_NOTATIONS = ("tied", "tuplet")
# The note value of a note: what an unplaced chord's first note hands to the note that leads.
_NOTE_VALUE = ("duration", "type", "dot", "time-modification")


def _insert_in_order(parent: Element, child: Element, order: tuple[str, ...]) -> None:
    """Insert ``child`` after every child of ``parent`` that comes no later in ``order``."""
    rank = order.index(child.tag)
    position = 0
    for i, el in enumerate(parent):
        if el.tag in order and order.index(el.tag) <= rank:
            position = i + 1
    parent.insert(position, child)


def _put(parent: Element, tag: str, text: str, order: tuple[str, ...]) -> None:
    """Give ``parent`` exactly one ``tag`` child with ``text``, in its schema place."""
    for el in parent.findall(tag):
        parent.remove(el)
    child = ET.Element(tag)
    child.text = text
    _insert_in_order(parent, child, order)


def _first_attributes(part_el: Element) -> Element:
    """The <attributes> at the start of the first measure (before any note); made when missing."""
    measure = part_el.find("measure")
    for el in measure:
        if el.tag in ("note", "backup", "forward"):
            break
        if el.tag == "attributes":
            return el
    attributes = ET.Element("attributes")
    measure.insert(0, attributes)
    return attributes


def _placed_tab(part_el: Element, solution: Solution) -> dict[int, tuple[int, int]]:
    """``id(element)`` -> (string, fret) for every <note> of every placed tie chain."""
    # A note's id is its index among the part's pitched notes in document order.
    index = {id(el): i for i, el in enumerate(e for e in part_el.iter("note")
                                              if e.find("pitch") is not None)}
    found: dict[int, tuple[int, int]] = {}
    for chain in _tie_chains(part_el):
        placement = solution.placements.get(index[id(chain[0])])
        if placement is not None:
            for note_el in chain:
                found[id(note_el)] = (placement.string, placement.fret)
    return found


def _divisions_text(value: Fraction) -> str:
    """A length in divisions as MusicXML writes it: whole, else an exact decimal when there is one."""
    if value.denominator == 1:
        return str(value.numerator)
    places, rest = 0, value.denominator
    for factor in (2, 5):
        count = 0
        while rest % factor == 0:
            rest //= factor
            count += 1
        places = max(places, count)
    if rest != 1:
        return f"{value.numerator}/{value.denominator}"  # only from a source that wrote one
    # Exactly ``places`` decimals: the value has no more.
    digits = str(abs(value.numerator * 10 ** places // value.denominator)).rjust(places + 1, "0")
    return f"{'-' if value < 0 else ''}{digits[:-places]}.{digits[-places:]}"


def _staff_count(part_el: Element) -> int:
    """How many staves the part has: its largest <staves>, or a larger staff number it uses."""
    count = 1
    for el in part_el.iter("staves"):
        count = max(count, _staff_number(el.text) or 1)
    # WHY also the numbers used: a note on a staff the part never declared must not end up
    # on the tab staff, where reading the file back would count it as tab.
    for el in part_el.iter("staff"):
        count = max(count, _staff_number(el.text) or 1)
    for el in part_el.iterfind("measure/attributes/*[@number]"):
        count = max(count, _staff_number(el.get("number")) or 1)
    return count


def _tab_voices(part_el: Element, staff: int) -> dict[str, str]:
    """The tab staff's voice for each voice of the part, in order of first appearance.

    No <voice> counts as voice 1. Numbers start at ``4 * (staff - 1) + 1``, as notation
    programs number the voices of later staves.
    """
    voices: dict[str, str] = {}
    for el in part_el.iter():
        if el.tag in ("note", "forward"):
            voice = _text(el, "voice") or "1"
            if voice not in voices:
                voices[voice] = str(4 * (staff - 1) + 1 + len(voices))
    return voices


def _tuning(inst: Instrument, staff: int) -> Element:
    """The tab staff's <staff-details>: one line per string, line 1 the lowest, capo included.

    WHY the capo is in the tuning and there is no <capo>: frets are counted from the capo,
    so a tuning raised by it makes every fret agree with its pitch in any program.
    """
    details = ET.Element("staff-details", number=str(staff))
    ET.SubElement(details, "staff-lines").text = str(len(inst.open_strings))
    for line, open_pitch in enumerate(reversed(inst.open_strings), start=1):
        sounding = open_pitch + inst.capo
        name = pitch_letter(sounding)
        tuning = ET.SubElement(details, "staff-tuning", line=str(line))
        ET.SubElement(tuning, "tuning-step").text = name[0]
        if name.endswith("#"):
            ET.SubElement(tuning, "tuning-alter").text = "1"
        ET.SubElement(tuning, "tuning-octave").text = str(sounding // 12 - 1)
    return details


def _add_tab_staff(part_el: Element, tab_of: dict[int, tuple[int, int]], inst: Instrument) -> None:
    """Add the TAB staff below a part's staves, with the placed notes written again on it.

    Each measure's tab material goes after its own content (before a closing barline),
    starting with a <backup> to the measure's start. WHY there: removing it leaves every
    note, rest and measure where it was, which is what lets the reader fold it back in.
    """
    staff = _staff_count(part_el) + 1
    voices = _tab_voices(part_el, staff)
    divisions = Fraction(1)
    planned: list[tuple[Element, list[Element]]] = []
    for position, measure in enumerate(part_el.findall("measure"), start=1):
        copies, end, divisions = _measure_on_tab(measure, measure.get("number") or str(position),
                                                 divisions, staff, voices, tab_of)
        if end > 0:
            back = ET.Element("backup")
            ET.SubElement(back, "duration").text = _divisions_text(end)
            copies.insert(0, back)
        elif end < 0:  # a source that backs up past its own start: go forward to it
            ahead = ET.Element("forward")
            ET.SubElement(ahead, "duration").text = _divisions_text(-end)
            ET.SubElement(ahead, "staff").text = str(staff)
            copies.insert(0, ahead)
        planned.append((measure, copies))
    for note_el in part_el.iter("note"):
        if note_el.find("pitch") is not None:
            _clear_tab(note_el)
    for measure, copies in planned:
        children = list(measure)
        at = len(children)
        while at and children[at - 1].tag == "barline":
            at -= 1
        measure[at:at] = copies
    for staves in part_el.iterfind("measure/attributes/staves"):
        staves.text = str(staff)
    attributes = _first_attributes(part_el)
    if attributes.find("staves") is None:
        _put(attributes, "staves", str(staff), _ATTRIBUTES_ORDER)
    clef = ET.Element("clef", number=str(staff))
    ET.SubElement(clef, "sign").text = "TAB"
    ET.SubElement(clef, "line").text = "5"
    _insert_in_order(attributes, clef, _ATTRIBUTES_ORDER)
    _insert_in_order(attributes, _tuning(inst, staff), _ATTRIBUTES_ORDER)


def _measure_on_tab(measure: Element, number: str, divisions: Fraction, staff: int,
                    voices: dict[str, str], tab_of: dict[int, tuple[int, int]]
                    ) -> tuple[list[Element], Fraction, Fraction]:
    """A measure's time-bearing elements as written on the tab staff.

    Returns the copies, where the measure's own content ends (in divisions, from its start)
    and the divisions in force after it.
    """
    copies: list[Element] = []
    cursor = Fraction(0)
    started = False
    children = list(measure)
    i = 0
    while i < len(children):
        el = children[i]
        i += 1
        if el.tag == "attributes":
            text = _text(el, "divisions")
            if text:
                value = _number(text, "<divisions> is not a usable number")
                # WHY: the copies come after the bar's content, where only the last time
                # unit is in force; earlier lengths would be read in the wrong unit.
                if started and value != divisions:
                    raise ValueError(f"the time unit changes inside bar {number}; "
                                     "a tab staff cannot be added")
                divisions = value
        elif el.tag == "backup":
            started = True
            cursor -= _duration(el, "a <backup> has no usable duration")
            copies.append(deepcopy(el))
        elif el.tag == "forward":
            started = True
            cursor += _duration(el, "a <forward> has no usable duration")
            ahead = deepcopy(el)
            _put(ahead, "voice", voices[_text(el, "voice") or "1"], _FORWARD_ORDER)
            _put(ahead, "staff", str(staff), _FORWARD_ORDER)
            copies.append(ahead)
        elif el.tag == "note":
            started = True
            group = [el]
            if el.find("rest") is None:
                # A chord: this note and the notes with <chord/> right after it.
                while (i < len(children) and children[i].tag == "note"
                       and children[i].find("chord") is not None and children[i].find("rest") is None):
                    group.append(children[i])
                    i += 1
                copies.extend(_chord_on_tab(group, staff, voices, tab_of))
            else:
                copies.append(_tab_copy(el, staff, voices))
            if el.find("chord") is None and el.find("grace") is None:
                cursor += _duration(el, "a note has no usable duration")
    return copies, cursor, divisions


def _chord_on_tab(group: list[Element], staff: int, voices: dict[str, str],
                  tab_of: dict[int, tuple[int, int]]) -> list[Element]:
    """A note or chord on the tab staff: its placed notes, or a rest of its length.

    When the first note is not placed, the first placed one leads and takes its note
    value, so time does not shift. Nothing is written for an unplaced grace note or chord
    note, which take no time.
    """
    head = group[0]
    placed = [el for el in group if id(el) in tab_of]
    if not placed:
        if head.find("grace") is not None or head.find("chord") is not None:
            return []
        return [_rest_on_tab(head, staff, voices)]
    copies = []
    for el in placed:
        copy = _tab_copy(el, staff, voices)
        if el is placed[0] and el is not head:
            _take_note_value(copy, head)
        _set_tab(copy, *tab_of[id(el)])
        copies.append(copy)
    return copies


def _tab_copy(el: Element, staff: int, voices: dict[str, str]) -> Element:
    """A copy of a note or rest for the tab staff: its own voice and staff, nothing drawn on notation only."""
    copy = deepcopy(el)
    for tag in _NOT_ON_TAB:
        for child in copy.findall(tag):
            copy.remove(child)
    for notations in copy.findall("notations"):
        for child in list(notations):
            if child.tag not in _TAB_NOTATIONS:
                notations.remove(child)
        if len(notations) == 0:
            copy.remove(notations)
    _put(copy, "voice", voices[_text(el, "voice") or "1"], _NOTE_ORDER)
    _put(copy, "staff", str(staff), _NOTE_ORDER)
    return copy


def _take_note_value(copy: Element, head: Element) -> None:
    """Give ``copy`` the place in time of ``head``: its <chord/> or none, its note value and tuplet."""
    for child in copy.findall("chord"):
        copy.remove(child)
    if head.find("chord") is not None:
        _insert_in_order(copy, ET.Element("chord"), _NOTE_ORDER)
    for tag in _NOTE_VALUE:
        for child in copy.findall(tag):
            copy.remove(child)
    for tag in _NOTE_VALUE:
        for child in head.findall(tag):
            _insert_in_order(copy, deepcopy(child), _NOTE_ORDER)
    tuplets = head.findall("notations/tuplet")
    if tuplets and copy.find("notations/tuplet") is None:
        notations = copy.find("notations")
        if notations is None:
            notations = ET.Element("notations")
            _insert_in_order(copy, notations, _NOTE_ORDER)
        notations.extend(deepcopy(t) for t in tuplets)


def _rest_on_tab(head: Element, staff: int, voices: dict[str, str]) -> Element:
    """A rest on the tab staff as long as ``head``, with its note value and tuplet."""
    rest = ET.Element("note")
    ET.SubElement(rest, "rest")
    for tag in _NOTE_VALUE:
        for child in head.findall(tag):
            _insert_in_order(rest, deepcopy(child), _NOTE_ORDER)
    _put(rest, "voice", voices[_text(head, "voice") or "1"], _NOTE_ORDER)
    _put(rest, "staff", str(staff), _NOTE_ORDER)
    tuplets = head.findall("notations/tuplet")
    if tuplets:
        ET.SubElement(rest, "notations").extend(deepcopy(t) for t in tuplets)
    return rest
