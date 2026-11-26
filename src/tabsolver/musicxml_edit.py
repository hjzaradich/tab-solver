"""Corrections on a MusicXML file: change a written symbol, then re-derive every pitch.

Printed music is symbols: a notehead on a line or space, maybe an accidental in front
of it, under a clef and a key signature; MusicXML stores the pitch derived from them
(``<step>``, ``<octave>``, ``<alter>``) on every note. Every correction here works on
the symbols of one part:

1. read every pitched element's written symbol: its ``(step, octave)`` and its printed
   accidental (the file's ``<accidental>`` elements when the part has any, otherwise
   derived from the alterations under the key signatures as they are now);
2. change a symbol (move a note, set its accidental), the key signature, the clef, or
   the notes themselves (delete one, add a chord note);
3. re-derive every alteration from the symbols (``tabsolver.written.derive_alters``) and
   write the file back so that it states its symbols: a note with a printed accidental
   has an ``<accidental>``, every other note has none, and ``<alter>`` is present exactly
   when it is not 0.

Each public function reads ``src`` (plain XML or .mxl), writes plain UTF-8 XML with a
declaration to ``dst`` (which may be ``src``), and returns an ``EditResult``: the new id
of every old note (ids as ``read_score`` gives them) and the id of a created note. Bad
input raises ``ValueError`` with a plain sentence, before anything is written. Loading,
part selection, the timing walk and tie chains come from ``tabsolver.musicxml``.
It does not edit rhythm, bar lines or layout.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element

from .musicxml import (_ACCIDENTALS, _chains, _load_tree, _measure_signatures, _score_root,
                       _select_part, _staff, _staff_one, _text, _walk_part, _Walked)
from .written import (ACCIDENTAL_OF_ALTER, TREBLE, Clef, derive_alters, diatonic, from_diatonic,
                      printed_accidentals, staff_position, usable_clef)

__all__ = ["ACCIDENTAL_CHOICES", "CLEF_SIGNS", "EditResult", "add_note", "delete_note", "move_note",
           "set_accidental", "set_clef", "set_key"]

#: Printed accidentals a correction can set (None removes the sign).
ACCIDENTAL_CHOICES = (None, "sharp", "flat", "natural")
#: Clef signs a correction can set.
CLEF_SIGNS = ("G", "F", "C")
_MAX_STEPS = 14
_OCTAVES = (0, 9)

_NO_NOTE = "That note is not in this piece."
_BAD_KEY = "A key signature has from 7 flats to 7 sharps."
_BAD_CLEF = "That clef is not supported."
_BAD_STEPS = "A note can move from 14 steps down to 14 steps up, and at least one step."
_BAD_ACCIDENTAL = "That accidental is not supported here."

# MusicXML order inside <note>: an <accidental> comes before these.
_AFTER_ACCIDENTAL = frozenset({"time-modification", "stem", "notehead", "notehead-text", "staff", "beam",
                               "notations", "lyric", "play", "listen"})
# MusicXML order inside <attributes> (divisions, key, time, staves, part-symbol, instruments,
# clef, ...): a <key> comes before these, a <clef> before the last six.
_AFTER_CLEF = frozenset({"clef", "staff-details", "transpose", "for-part", "directive", "measure-style"})
_AFTER_KEY = _AFTER_CLEF | {"key", "time", "staves", "part-symbol", "instruments"}
# What a rest does not have: everything that belongs to a sounding notehead.
_NOT_ON_A_REST = ("accidental", "stem", "tie", "notations", "notehead", "beam")


@dataclass(frozen=True)
class EditResult:
    """What an edit did to the note ids (``read_score`` ids, a tie chain known by its first element)."""
    id_map: dict[int, int | None]   # every old note id -> its new id, or None if the note no longer exists
    new_id: int | None = None       # id of a note the edit created


@dataclass
class _Symbol:
    """One pitched element as written; changed by an edit, then turned back into a pitch."""
    step: str
    octave: int
    printed: str | None   # a name in written.ALTER_OF_ACCIDENTAL, or None
    alter: int            # as read before the edit


@dataclass(frozen=True)
class _Gone:
    """A deleted element as it was: what a neighbour's tie may have pointed at."""
    pitch: int
    onset: Fraction
    duration: Fraction
    tie_start: bool
    tie_stop: bool
    element: Element


@dataclass(frozen=True)
class _Spot:
    """A written note as ``written.derive_alters`` sees it."""
    measure_index: int
    onset: Fraction
    step: str
    octave: int
    alter: int


# ---------------------------------------------------------------- the public edits

def set_key(src: Path, dst: Path, *, part: int = 0, fifths: int) -> EditResult:
    """One key signature, ``fifths`` (-7..7), for the whole part.

    Every ``<key>`` of the part is removed and ``<key><fifths>N</fifths></key>`` is put in
    the first measure's ``<attributes>``. The printed accidentals are read under the old
    keys first, so a note the scanner read as a plain F becomes F# in a key of one sharp,
    and a note printed with a natural stays natural.
    """
    if not _whole(fifths, -7, 7):
        raise ValueError(_BAD_KEY)
    edit = _Edit(src, part)
    edit.remove_signatures("key", lambda el: True)
    key = ET.Element("key")
    ET.SubElement(key, "fifths").text = str(fifths)
    _insert(edit.first_attributes(), key, _AFTER_KEY)
    return edit.finish(dst)


def set_clef(src: Path, dst: Path, *, part: int = 0, sign: str, line: int,
             octave_change: int = 0) -> EditResult:
    """One clef, ``(sign, line, octave_change)``, for staff 1 of the whole part.

    Every staff-1 note keeps its position on the staff: its ``(step, octave)`` moves by
    the difference between the clef it was under (treble when the file has none) and the
    new one. Later staff-1 clefs are removed; other staves are untouched.
    """
    if sign not in CLEF_SIGNS or not _whole(line, 1, 5) or not _whole(octave_change, -2, 2):
        raise ValueError(_BAD_CLEF)
    new: Clef = (sign, line, octave_change)
    edit = _Edit(src, part)
    for p in edit.walked.pitched:
        if _staff(p.element) != 1:
            continue
        symbol = edit.symbols[p.element]
        old = edit.clef_at(p.measure_index)
        shift = (staff_position(symbol.step, symbol.octave, old)
                 - staff_position(symbol.step, symbol.octave, new))
        symbol.step, symbol.octave = from_diatonic(diatonic(symbol.step, symbol.octave) + shift)
    numbered = any(c.get("number") for c in edit.part_el.iter("clef"))
    edit.remove_signatures("clef", _staff_one)
    clef = ET.Element("clef", {"number": "1"} if numbered else {})
    ET.SubElement(clef, "sign").text = sign
    ET.SubElement(clef, "line").text = str(line)
    if octave_change:
        ET.SubElement(clef, "clef-octave-change").text = str(octave_change)
    _insert(edit.first_attributes(), clef, _AFTER_CLEF)
    return edit.finish(dst)


def move_note(src: Path, dst: Path, *, part: int = 0, note_id: int, steps: int) -> EditResult:
    """Move a note ``steps`` diatonic steps (-14..14, not 0); every element of its tie chain
    moves, and loses its printed accidental. Later notes on its old and new line in the
    bar follow the printed signs, as in print."""
    if not _whole(steps, -_MAX_STEPS, _MAX_STEPS) or steps == 0:
        raise ValueError(_BAD_STEPS)
    edit = _Edit(src, part)
    chain = edit.chain(note_id)
    target = _moved(edit.symbols[chain[0]], steps)
    for el in chain:
        symbol = edit.symbols[el]
        symbol.step, symbol.octave = target
        symbol.printed = None
    return edit.finish(dst)


def set_accidental(src: Path, dst: Path, *, part: int = 0, note_id: int,
                   accidental: str | None) -> EditResult:
    """Set (``"sharp"``, ``"flat"``, ``"natural"``) or remove (None) the printed accidental of
    a note (the first element of its tie chain); later notes on that line in the bar follow."""
    if accidental not in ACCIDENTAL_CHOICES or isinstance(accidental, bool):
        raise ValueError(_BAD_ACCIDENTAL)
    edit = _Edit(src, part)
    edit.symbols[edit.chain(note_id)[0]].printed = accidental
    return edit.finish(dst)


def delete_note(src: Path, dst: Path, *, part: int = 0, note_id: int) -> EditResult:
    """Remove a note, never changing when anything else sounds. For each element of its
    tie chain: a chord member is removed; a chord's first note is removed and the next
    member takes its place; a grace note is removed; any other note becomes a rest of the
    same length. Ties of other notes that pointed at a removed element are removed too."""
    edit = _Edit(src, part)
    chain = edit.chain(note_id)
    # Read before the elements lose their ties below.
    gone = [_Gone(p.pitch, p.onset, p.duration, p.has_tie("start"), p.has_tie("stop"), p.element)
            for p in (edit.pitched_of[el] for el in chain)]
    for el in chain:
        measure = edit.measure_of[el]
        members = _chord_members(measure, el)
        if el.find("chord") is not None or (el.find("grace") is not None and not members):
            measure.remove(el)
        elif members:
            _promote(members[0], el)
            measure.remove(el)
        else:
            _make_rest(el)
        del edit.symbols[el]
    edit.untie_neighbours(gone)
    return edit.finish(dst)


def add_note(src: Path, dst: Path, *, part: int = 0, note_id: int, steps: int) -> EditResult:
    """Add a chord note ``steps`` diatonic steps (-14..14, not 0) from a note.

    The new ``<note>`` goes right after the note's first element, with ``<chord/>`` and the
    same duration, voice, type, dots, staff and stem; no printed accidental and no ties, so
    it takes the alteration in force on its line. Refused for a grace note and when the
    chord already has a note on that line and octave.
    """
    if not _whole(steps, -_MAX_STEPS, _MAX_STEPS) or steps == 0:
        raise ValueError(_BAD_STEPS)
    edit = _Edit(src, part)
    el = edit.chain(note_id)[0]
    if el.find("grace") is not None:
        raise ValueError("A note cannot be added to a grace note.")
    step, octave = _moved(edit.symbols[el], steps)
    measure = edit.measure_of[el]
    if any((s.step, s.octave) == (step, octave)
           for s in (edit.symbols[m] for m in _chord_of(measure, el))):
        raise ValueError("That chord already has this note.")
    new = _chord_note(el, step, octave)
    measure.insert(list(measure).index(el) + 1, new)
    edit.symbols[new] = _Symbol(step, octave, None, 0)
    return edit.finish(dst, created=new)


# ---------------------------------------------------------------- one edit in progress

class _Edit:
    """A parsed file, its part, and every pitched element's written symbol before the edit."""

    def __init__(self, src: Path, part: int) -> None:
        self.tree = _load_tree(src)
        self.part_el = _select_part(_score_root(self.tree), part)
        self.walked: _Walked = _walk_part(self.part_el)
        pitched = self.walked.pitched
        chains = _chains(pitched)
        self.pitched_of = {p.element: p for p in pitched}
        self.chains = {chain[0].index: [p.element for p in chain] for chain in chains}
        self.old_ids = {chain[0].element: chain[0].index for chain in chains}
        # Element -> the element it continues (a tie). Edits keep chains whole, so the
        # chains read now are the chains the re-derivation follows.
        self.previous = {b.element: a.element for chain in chains for a, b in zip(chain, chain[1:])}
        self.measure_of = {el: m for m in self.part_el.findall("measure") for el in m.findall("note")}
        keys = _keys(self.walked)
        self._clefs = _clefs(self.walked)

        alters = [_alter_of(p.element) for p in pitched]
        steps = [(_text(p.element.find("pitch"), "step"), int(_text(p.element.find("pitch"), "octave")))
                 for p in pitched]
        if any(True for _ in self.part_el.iter("accidental")):
            printed = [_printed_of(p.element, alters[i]) for i, p in enumerate(pitched)]
        else:
            spots = [_Spot(p.measure_index, p.onset, *steps[i], alters[i]) for i, p in enumerate(pitched)]
            printed = printed_accidentals(spots, [p.element in self.previous for p in pitched], keys)
        self.symbols = {p.element: _Symbol(*steps[i], printed[i], alters[i]) for i, p in enumerate(pitched)}

    def chain(self, note_id: object) -> list[Element]:
        """The elements of note ``note_id``'s tie chain; ValueError when there is no such note."""
        if type(note_id) is not int or note_id not in self.chains:
            raise ValueError(_NO_NOTE)
        return self.chains[note_id]

    def clef_at(self, measure_index: int) -> Clef:
        """The staff-1 clef in force in a measure (treble when there is none)."""
        return self._clefs[measure_index]

    def first_attributes(self) -> Element:
        """The first measure's first <attributes>, created after any leading <print> if missing."""
        measure = self.part_el.find("measure")
        if measure is None:
            raise ValueError("the part has no measures")
        attrs = measure.find("attributes")
        if attrs is None:
            attrs = ET.Element("attributes")
            at = 0
            while at < len(measure) and measure[at].tag == "print":
                at += 1
            measure.insert(at, attrs)
        return attrs

    def remove_signatures(self, tag: str, keep_test) -> None:
        """Remove every ``tag`` (key or clef) of the part that ``keep_test`` selects; an
        <attributes> left empty by that goes too."""
        for measure in self.part_el.findall("measure"):
            for attrs in measure.findall("attributes"):
                found = [el for el in attrs.findall(tag) if keep_test(el)]
                for el in found:
                    attrs.remove(el)
                if found and len(attrs) == 0:
                    measure.remove(attrs)

    def untie_neighbours(self, gone: list[_Gone]) -> None:
        """Remove the ties of remaining notes that pointed at an element in ``gone``."""
        gone_set = {g.element for g in gone}
        for p in self.walked.pitched:
            if p.element in gone_set:
                continue
            for g in gone:
                if g.pitch != p.pitch:
                    continue
                if p.has_tie("start") and g.tie_stop and p.onset + p.duration == g.onset:
                    _untie(p.element, "start")
                if p.has_tie("stop") and g.tie_start and g.onset + g.duration == p.onset:
                    _untie(p.element, "stop")

    def finish(self, dst: Path, created: Element | None = None) -> EditResult:
        """Re-derive every alteration from the symbols, write the file, map the ids."""
        walked = _walk_part(self.part_el)  # the timing after the edit (it never moves a note)
        pitched = walked.pitched
        index = {p.element: p.index for p in pitched}
        # A tie continuation takes the written pitch of the element it continues.
        for p in pitched:
            before = self.previous.get(p.element)
            if before in index:
                mine, theirs = self.symbols[p.element], self.symbols[before]
                mine.step, mine.octave = theirs.step, theirs.octave
        symbols = [self.symbols[p.element] for p in pitched]
        spots = [_Spot(p.measure_index, p.onset, s.step, s.octave, s.alter) for p, s in zip(pitched, symbols)]
        previous = [index.get(self.previous.get(p.element)) for p in pitched]
        alters = derive_alters(spots, [s.printed for s in symbols], previous, _keys(walked))
        for p, s, alter in zip(pitched, symbols, alters):
            _write_note(p.element, s.step, s.octave, alter, s.printed)

        final = _chains(_walk_part(self.part_el).pitched)
        new_ids = {p.element: chain[0].index for chain in final for p in chain}
        self.tree.write(dst, encoding="UTF-8", xml_declaration=True)
        return EditResult({old: new_ids.get(el) for el, old in self.old_ids.items()},
                          new_ids.get(created) if created is not None else None)


# ---------------------------------------------------------------- reading symbols

def _whole(value: object, low: int, high: int) -> bool:
    # type() rather than isinstance(): True is not 1 step.
    return type(value) is int and low <= value <= high


def _alter_of(note_el: Element) -> int:
    return int(float(_text(note_el.find("pitch"), "alter", "0")))


def _printed_of(note_el: Element, alter: int) -> str | None:
    """The printed accidental of an element in a file that prints them."""
    text = _text(note_el, "accidental")
    if not text:
        return None
    # A sign we cannot name (e.g. "natural-sharp") still printed the note's own alteration.
    return _ACCIDENTALS.get(text) or ACCIDENTAL_OF_ALTER.get(alter)


def _keys(walked: _Walked) -> list[int]:
    """The staff-1 key signature (fifths) in force in each measure; 0 before any."""
    keys, key = [], 0
    for m in walked.measures:
        found = _measure_signatures(m.attributes)[0]
        key = found if found is not None else key
        keys.append(key)
    return keys


def _clefs(walked: _Walked) -> list[Clef]:
    """The staff-1 clef in force in each measure: the last usable one so far, else treble."""
    clefs, clef = [], TREBLE
    for m in walked.measures:
        found = _measure_signatures(m.attributes)[2]
        if found is not None:
            clef = found if usable_clef(found) else TREBLE
        clefs.append(clef)
    return clefs


def _moved(symbol: _Symbol, steps: int) -> tuple[str, int]:
    step, octave = from_diatonic(diatonic(symbol.step, symbol.octave) + steps)
    if octave < _OCTAVES[0]:
        raise ValueError("That note cannot go any lower.")
    if octave > _OCTAVES[1]:
        raise ValueError("That note cannot go any higher.")
    return step, octave


# ---------------------------------------------------------------- writing

def _insert(parent: Element, child: Element, after: frozenset[str]) -> None:
    """Insert ``child`` before the first child of ``parent`` whose tag is in ``after``."""
    at = next((i for i, c in enumerate(parent) if c.tag in after), len(parent))
    parent.insert(at, child)


def _write_note(note_el: Element, step: str, octave: int, alter: int, printed: str | None) -> None:
    """Make a note's <pitch> and <accidental> say exactly this; untouched where they already do."""
    pitch = note_el.find("pitch")
    step_el, octave_el, alter_el = pitch.find("step"), pitch.find("octave"), pitch.find("alter")
    if _text(pitch, "step") != step:
        step_el.text = step
    if _text(pitch, "octave") != str(octave):
        octave_el.text = str(octave)
    if alter == 0:
        if alter_el is not None:
            pitch.remove(alter_el)
    elif alter_el is None:
        alter_el = ET.Element("alter")
        alter_el.text = str(alter)
        pitch.insert(list(pitch).index(step_el) + 1, alter_el)
    elif _alter_of(note_el) != alter:
        alter_el.text = str(alter)

    accidental = note_el.find("accidental")
    if printed is None:
        if accidental is not None:
            note_el.remove(accidental)
    elif accidental is None:
        accidental = ET.Element("accidental")
        accidental.text = printed
        _insert(note_el, accidental, _AFTER_ACCIDENTAL)
    elif _ACCIDENTALS.get((accidental.text or "").strip()) != printed:
        accidental.text = printed  # its attributes (cautionary, parentheses, ...) stay


def _chord_members(measure: Element, note_el: Element) -> list[Element]:
    """The <chord/> notes that follow ``note_el`` (none when it is a chord member itself)."""
    if note_el.find("chord") is not None:
        return []
    children = list(measure)
    members = []
    for el in children[children.index(note_el) + 1:]:
        if el.tag != "note":
            if el.tag in ("backup", "forward"):
                break
            continue
        if el.find("chord") is None:
            break
        members.append(el)
    return members


def _chord_of(measure: Element, note_el: Element) -> list[Element]:
    """Every pitched note of the chord ``note_el`` belongs to (itself included)."""
    children = list(measure)
    head = note_el
    for el in reversed(children[:children.index(note_el)]):
        if head.find("chord") is None:
            break
        if el.tag == "note":
            head = el
    return [el for el in [head, *_chord_members(measure, head)] if el.find("pitch") is not None]


def _promote(member: Element, head: Element) -> None:
    """Make the first chord member the chord's first note in place of ``head``."""
    member.remove(member.find("chord"))
    # WHY: the first note of a chord is what moves time on. A member of another length
    # would shift every later note, so it takes the length of the note it replaces.
    head_duration, duration = head.find("duration"), member.find("duration")
    if head_duration is not None and duration is not None and \
            (head_duration.text or "").strip() != (duration.text or "").strip():
        duration.text = head_duration.text


def _make_rest(note_el: Element) -> None:
    """Turn a note into a rest of the same length (duration, voice, type, dots, staff stay)."""
    pitch = note_el.find("pitch")
    at = list(note_el).index(pitch)
    note_el.remove(pitch)
    note_el.insert(at, ET.Element("rest"))
    for tag in _NOT_ON_A_REST:
        for el in note_el.findall(tag):
            note_el.remove(el)


def _untie(note_el: Element, kind: str) -> None:
    """Remove a note's <tie type=kind> and its <tied type=kind> drawing."""
    for tie in note_el.findall("tie"):
        if tie.get("type") == kind:
            note_el.remove(tie)
    for notations in note_el.findall("notations"):
        for tied in notations.findall("tied"):
            if tied.get("type") == kind:
                notations.remove(tied)
        if len(notations) == 0:
            note_el.remove(notations)


def _chord_note(model: Element, step: str, octave: int) -> Element:
    """A new chord note at (step, octave) with ``model``'s duration, voice, type, dots, stem, staff."""
    note = ET.Element("note")
    ET.SubElement(note, "chord")
    pitch = ET.SubElement(note, "pitch")
    ET.SubElement(pitch, "step").text = step
    ET.SubElement(pitch, "octave").text = str(octave)
    for tag in ("duration", "voice", "type", "dot", "stem", "staff"):
        for el in model.findall(tag):
            copy = ET.SubElement(note, tag, dict(el.attrib))
            copy.text = el.text
    return note
