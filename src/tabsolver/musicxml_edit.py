"""Corrections on a MusicXML file: change a written symbol, then re-derive the pitches it affects.

Printed music is symbols: a notehead on a line or space, maybe an accidental in front
of it, under a clef and a key signature; MusicXML stores the pitch derived from them
(``<step>``, ``<octave>``, ``<alter>``) on every note. Every correction here works on
the symbols of one part:

1. read every pitched element's written symbol: its ``(step, octave)``, its staff, the
   clef and key in force where it stands (the attributes before it in document order,
   per staff), and its printed accidental (the file's ``<accidental>`` elements when the
   part has any, otherwise derived from the alterations under the keys as they are now);
2. derive every alteration from those symbols as they are: the *baseline*;
3. change a symbol (move a note, set its accidental), the key signature, the clef, or
   the notes themselves (delete one, add a chord note);
4. derive every alteration again and write back only what the edit changed: the notes
   whose symbol changed, and the notes whose derived alteration now differs from the
   baseline (a later note on the line of a changed accidental, every note a new key
   reaches). Every other note keeps its elements exactly as they were, even when the
   file's own ``<alter>`` disagrees with the signs (engraving conventions, scanner
   slips): a correction never changes the pitch of a note it was not meant to change.

A written note states its symbol: a printed accidental is an ``<accidental>``, and
``<alter>`` is present exactly when it is not 0. In a file that printed no accidentals,
writing one makes the file "print its accidentals" (the readers then trust them
exactly), so the signs the other notes had by derivation are written with it (their
``<alter>`` is not touched).

Each public function reads ``src`` (plain XML or .mxl), writes plain UTF-8 XML with a
declaration to ``dst`` (which may be ``src``), and returns an ``EditResult``: the new id
of every old note (ids as ``read_score`` gives them), the id of a created note, and
whether anything changed (an edit that changes nothing writes nothing). Bad input raises
``ValueError`` with a plain sentence, before anything is written. Loading, part
selection, the timing walk and tie chains come from ``tabsolver.musicxml``. It does not
edit rhythm, bar lines or layout.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element

from .musicxml import (_ACCIDENTALS, _USUAL_CLEF_LINE, _chains, _load_tree, _score_root, _select_part,
                       _staff, _staff_one, _text, _walk_part)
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
_WHOLE = re.compile(r"[+-]?\d+")

# MusicXML order inside <note>: an <accidental> comes before these, a <type> before the
# accidental, <notations> before the last three.
_AFTER_ACCIDENTAL = frozenset({"time-modification", "stem", "notehead", "notehead-text", "staff", "beam",
                               "notations", "lyric", "play", "listen"})
_AFTER_TYPE = _AFTER_ACCIDENTAL | {"dot", "accidental"}
_AFTER_NOTATIONS = frozenset({"lyric", "play", "listen"})
# MusicXML order inside <attributes> (divisions, key, time, staves, part-symbol, instruments,
# clef, ...): a <key> comes before these, a <clef> before the last six.
_AFTER_CLEF = frozenset({"clef", "staff-details", "transpose", "for-part", "directive", "measure-style"})
_AFTER_KEY = _AFTER_CLEF | {"key", "time", "staves", "part-symbol", "instruments"}
# What a rest does not have: everything that belongs to a sounding notehead.
_NOT_ON_A_REST = ("accidental", "stem", "tie", "notehead", "beam")
# Notations that pair with another note's (a start with a stop). A rest may carry them,
# so they stay with a note that becomes a rest or hand over to the chord a note leaves.
_PAIRED = ("slur", "tuplet")


@dataclass(frozen=True)
class EditResult:
    """What an edit did to the note ids (``read_score`` ids, a tie chain known by its first element).

    The ids are those of the file as written. If the edit makes a linked tab staff a plain
    copy of the notes, the next load folds it and the ids change, which ``to_plain_xml`` reports.
    """
    id_map: dict[int, int | None]   # every old note id -> its new id, or None if the note no longer exists
    new_id: int | None = None       # id of a note the edit created
    changed: bool = True            # False: the edit would change nothing, and nothing was written
    # The part had key (or staff-1 clef) changes that one key (clef) for the whole part replaced.
    replaced_key_changes: bool = False
    replaced_clef_changes: bool = False


@dataclass
class _Symbol:
    """One pitched element as written; changed by an edit, then turned back into a pitch."""
    step: str
    octave: int
    printed: str | None   # a name in written.ALTER_OF_ACCIDENTAL, or None
    alter: int            # as stored before the edit


@dataclass(frozen=True)
class _Spot:
    """A written note as ``written.derive_alters`` sees it."""
    measure_index: int
    onset: Fraction
    step: str
    octave: int
    alter: int
    staff: int


@dataclass(frozen=True)
class _Context:
    """The key signature (fifths) and clef in force where a note stands, on its staff."""
    key: int
    clef: Clef


@dataclass(frozen=True)
class _Gone:
    """A deleted element as it was: what a neighbour's tie may have pointed at."""
    pitch: int
    onset: Fraction
    duration: Fraction
    tie_start: bool
    tie_stop: bool
    element: Element


# ---------------------------------------------------------------- the public edits

def set_key(src: Path, dst: Path, *, part: int = 0, fifths: int) -> EditResult:
    """One key signature, ``fifths`` (-7..7), for the whole part.

    Every ``<key>`` of the part is removed and one goes at the very start of the first
    measure (it keeps the first key's ``<mode>`` when the fifths stay the same). The
    printed accidentals are read under the old keys first, so a note the scanner read as
    a plain F becomes F# in a key of one sharp, and a note printed with a natural stays
    natural. Nothing changes when that key is already the only one in force.
    """
    if not _whole(fifths, -7, 7):
        raise ValueError(_BAD_KEY)
    edit = _Edit(src, part)
    keys = list(edit.part_el.iter("key"))
    if (all(c.key == fifths for c in edit.context.values())
            and all(_fifths(k) == fifths for k in keys)):
        return edit.unchanged()
    first = next((k for k in keys if k.get("number") in (None, "1")), None)
    key = ET.Element("key") if first is None else copy.deepcopy(first)
    key.attrib.pop("number", None)
    if first is None or _fifths(first) != fifths:
        for tag in ("cancel", "mode"):  # they described the old key
            for el in key.findall(tag):
                key.remove(el)
    fifths_el = key.find("fifths")
    if fifths_el is None:
        fifths_el = ET.Element("fifths")
        key.insert(0, fifths_el)
    fifths_el.text = str(fifths)
    # A key change: more than one key in force at the notes (a piece may start with none),
    # or more than one key written.
    changes = (len({c.key for c in edit.context.values()}) > 1
               or len({_fifths(k) for k in keys} - {None}) > 1)
    edit.remove_signatures("key", lambda el: True)
    _insert(edit.start_attributes(), key, _AFTER_KEY)
    return edit.finish(dst, replaced_key_changes=changes)


def set_clef(src: Path, dst: Path, *, part: int = 0, sign: str, line: int,
             octave_change: int = 0) -> EditResult:
    """One clef, ``(sign, line, octave_change)``, for staff 1 of the whole part.

    Every staff-1 note keeps its position on the staff: its ``(step, octave)`` moves by
    the difference between the clef in force where it stands (the attributes before it;
    treble when there is none) and the new one. The other staff-1 clefs are removed and
    the new one goes at the very start of the first measure; other staves are untouched.
    Nothing changes when that clef is already the only staff-1 clef.
    """
    if sign not in CLEF_SIGNS or not _whole(line, 1, 5) or not _whole(octave_change, -2, 2):
        raise ValueError(_BAD_CLEF)
    new: Clef = (sign, line, octave_change)
    edit = _Edit(src, part)
    staff_one = [c for c in edit.part_el.iter("clef") if _staff_one(c)]
    if (staff_one and all(_clef_of(c) == new for c in staff_one)
            and all(c.clef == new for el, c in edit.context.items() if _staff(el) == 1)):
        return edit.unchanged()
    for p in edit.pitched:
        if _staff(p.element) != 1:
            continue
        symbol = edit.symbols[p.element]
        old = edit.context[p.element].clef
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
    _insert(edit.start_attributes(), clef, _AFTER_CLEF)
    changes = (len({_clef_of(c) for c in staff_one}) > 1
               or len({c.clef for el, c in edit.context.items() if _staff(el) == 1}) > 1)
    return edit.finish(dst, replaced_clef_changes=changes)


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
    a note (the first element of its tie chain); later notes on that line in the bar follow.
    Nothing changes when the note already prints that."""
    if accidental not in ACCIDENTAL_CHOICES or isinstance(accidental, bool):
        raise ValueError(_BAD_ACCIDENTAL)
    edit = _Edit(src, part)
    symbol = edit.symbols[edit.chain(note_id)[0]]
    if symbol.printed == accidental:
        return edit.unchanged()
    symbol.printed = accidental
    return edit.finish(dst)


def delete_note(src: Path, dst: Path, *, part: int = 0, note_id: int) -> EditResult:
    """Remove a note, never changing when anything else sounds.

    For each element of its tie chain: a chord member is removed (its slur and tuplet
    ends pass to the chord's first note); a chord's first note is removed and the next
    member takes its place, its length, type and dots (and its slur and tuplet ends); a
    grace note is removed with the other end of its slurs and tuplets; any other note
    becomes a rest of the same length, which keeps its slur and tuplet ends. Ties of
    other notes that pointed at a removed element are removed too.
    """
    edit = _Edit(src, part)
    chain = edit.chain(note_id)
    # Read before the elements lose their ties below.
    gone = [_Gone(p.pitch, p.onset, p.duration, p.has_tie("start"), p.has_tie("stop"), p.element)
            for p in (edit.pitched_of[el] for el in chain)]
    for el in chain:
        measure = edit.measure_of[el]
        members = _chord_members(measure, el)
        if el.find("chord") is not None:
            _hand_over(el, _chord_head(measure, el))
            measure.remove(el)
        elif members:
            _promote(members[0], el)
            measure.remove(el)
        elif el.find("grace") is not None:
            _drop_pairs(edit.part_el, el)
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
    """A parsed file, its part, every pitched element's written symbol and context before
    the edit, and the alterations those derive to (the baseline)."""

    def __init__(self, src: Path, part: int) -> None:
        self.tree = _load_tree(src)
        self.part_el = _select_part(_score_root(self.tree), part)
        self.pitched = _walk_part(self.part_el).pitched
        chains = _chains(self.pitched)
        self.pitched_of = {p.element: p for p in self.pitched}
        self.chains = {chain[0].index: [p.element for p in chain] for chain in chains}
        self.old_ids = {chain[0].element: chain[0].index for chain in chains}
        # Element -> the element it continues (a tie). Edits keep chains whole, so the
        # chains read now are the chains the re-derivation follows.
        self.previous = {b.element: a.element for chain in chains for a, b in zip(chain, chain[1:])}
        self.measure_of = {el: m for m in self.part_el.findall("measure") for el in m.findall("note")}
        self.context = _context(self.part_el)
        self.had_signs = any(True for _ in self.part_el.iter("accidental"))

        spots = [_spot_of(p, self.context) for p in self.pitched]
        keys = [self.context[p.element].key for p in self.pitched]
        if self.had_signs:
            printed = [_printed_of(p.element, spots[i].alter) for i, p in enumerate(self.pitched)]
        else:
            printed = printed_accidentals(spots, [p.element in self.previous for p in self.pitched], keys)
        self.symbols = {p.element: _Symbol(s.step, s.octave, printed[i], s.alter)
                        for i, (p, s) in enumerate(zip(self.pitched, spots))}
        self.original = {el: (s.step, s.octave, s.printed) for el, s in self.symbols.items()}
        index = {p.element: p.index for p in self.pitched}
        previous = [index.get(self.previous.get(p.element)) for p in self.pitched]
        baseline = derive_alters(spots, printed, previous, keys)
        self.baseline = {p.element: baseline[i] for i, p in enumerate(self.pitched)}

    def chain(self, note_id: object) -> list[Element]:
        """The elements of note ``note_id``'s tie chain; ValueError when there is no such note."""
        if type(note_id) is not int or note_id not in self.chains:
            raise ValueError(_NO_NOTE)
        return self.chains[note_id]

    def unchanged(self) -> EditResult:
        """The result of an edit that would change nothing: every id stays, nothing is written."""
        return EditResult({i: i for i in self.chains}, None, changed=False)

    def start_attributes(self) -> Element:
        """An <attributes> at the very start of the first measure (after any <print>);
        made there when the measure's first <attributes> stands later or is missing."""
        measure = self.part_el.find("measure")
        if measure is None:
            raise ValueError("the part has no measures")
        at = 0
        while at < len(measure) and measure[at].tag == "print":
            at += 1
        if at < len(measure) and measure[at].tag == "attributes":
            return measure[at]
        attrs = ET.Element("attributes")
        measure.insert(at, attrs)
        return attrs

    def remove_signatures(self, tag: str, selects) -> None:
        """Remove every ``tag`` (key or clef) of the part that ``selects`` picks; an
        <attributes> left empty by that goes too."""
        for measure in self.part_el.findall("measure"):
            for attrs in measure.findall("attributes"):
                found = [el for el in attrs.findall(tag) if selects(el)]
                for el in found:
                    attrs.remove(el)
                if found and len(attrs) == 0:
                    measure.remove(attrs)

    def untie_neighbours(self, gone: list[_Gone]) -> None:
        """Remove the ties of remaining notes that pointed at an element in ``gone``."""
        gone_set = {g.element for g in gone}
        for p in self.pitched:
            if p.element in gone_set:
                continue
            for g in gone:
                if g.pitch != p.pitch:
                    continue
                if p.has_tie("start") and g.tie_stop and p.onset + p.duration == g.onset:
                    _untie(p.element, "start")
                if p.has_tie("stop") and g.tie_start and g.onset + g.duration == p.onset:
                    _untie(p.element, "stop")

    def finish(self, dst: Path, created: Element | None = None, **replaced: bool) -> EditResult:
        """Derive the alterations again, write what changed, write the file, map the ids;
        ``replaced`` passes ``replaced_key_changes``/``replaced_clef_changes`` on."""
        pitched = _walk_part(self.part_el).pitched  # the timing after the edit (it never moves a note)
        context = _context(self.part_el)
        index = {p.element: p.index for p in pitched}
        # The notes the edit itself changed; a tie continuation of one takes its spelling.
        targets = {p.element for p in pitched if p.element not in self.original
                   or self.original[p.element] != _written(self.symbols[p.element])}
        for chain in self.chains.values():
            for a, b in zip(chain, chain[1:]):
                if a in targets and a in index and b in index:
                    mine, theirs = self.symbols[b], self.symbols[a]
                    mine.step, mine.octave = theirs.step, theirs.octave
                    targets.add(b)
        symbols = [self.symbols[p.element] for p in pitched]
        spots = [_Spot(p.measure_index, p.onset, s.step, s.octave, s.alter, _staff(p.element))
                 for p, s in zip(pitched, symbols)]
        previous = [index.get(self.previous.get(p.element)) for p in pitched]
        alters = derive_alters(spots, [s.printed for s in symbols], previous,
                               [context[p.element].key for p in pitched])
        written = set()
        for p, s, alter in zip(pitched, symbols, alters):
            # WHY the baseline: only what the edit changed is written, so a note whose
            # stored pitch disagrees with the signs (a convention, a scanner slip) and that
            # the edit does not reach keeps it.
            if p.element in targets or alter != self.baseline.get(p.element):
                _write_note(p.element, s.step, s.octave, alter, s.printed)
                written.add(p.element)
        if not self.had_signs and any(self.symbols[el].printed for el in written):
            for p in pitched:
                if p.element not in written:
                    _write_accidental(p.element, self.symbols[p.element].printed)

        final = _chains(_walk_part(self.part_el).pitched)
        new_ids = {p.element: chain[0].index for chain in final for p in chain}
        self.tree.write(dst, encoding="UTF-8", xml_declaration=True)
        return EditResult({old: new_ids.get(el) for el, old in self.old_ids.items()},
                          new_ids.get(created) if created is not None else None, **replaced)


# ---------------------------------------------------------------- reading symbols

def _whole(value: object, low: int, high: int) -> bool:
    # type() rather than isinstance(): True is not 1 step.
    return type(value) is int and low <= value <= high


def _written(symbol: _Symbol) -> tuple[str, int, str | None]:
    return (symbol.step, symbol.octave, symbol.printed)


def _alter_of(note_el: Element) -> int:
    return int(float(_text(note_el.find("pitch"), "alter", "0")))


def _spot_of(p, context: dict[Element, _Context]) -> _Spot:
    pitch = p.element.find("pitch")
    return _Spot(p.measure_index, p.onset, _text(pitch, "step"), int(_text(pitch, "octave")),
                 _alter_of(p.element), _staff(p.element))


def _printed_of(note_el: Element, alter: int) -> str | None:
    """The printed accidental of an element in a file that prints them."""
    text = _text(note_el, "accidental")
    if not text:
        return None
    # A sign we cannot name (e.g. "natural-sharp") still printed the note's own alteration.
    return _ACCIDENTALS.get(text) or ACCIDENTAL_OF_ALTER.get(alter)


def _fifths(key_el: Element | None) -> int | None:
    text = _text(key_el, "fifths") if key_el is not None else None
    return int(text) if text is not None and _WHOLE.fullmatch(text) else None


def _clef_of(clef_el: Element) -> Clef:
    """A <clef> as (sign, line, octave change); one that says nothing about pitch is treble."""
    sign = (_text(clef_el, "sign") or "").upper()
    line = _text(clef_el, "line")
    change = _text(clef_el, "clef-octave-change")
    clef = (sign, int(line) if line and line.isdigit() else _USUAL_CLEF_LINE.get(sign, 2),
            int(change) if change and _WHOLE.fullmatch(change) else 0)
    return clef if usable_clef(clef) else TREBLE


def _context(part_el: Element) -> dict[Element, _Context]:
    """The key and clef in force at every pitched <note>, from the attributes before it in
    document order. A <key> without a number holds for every staff; a <clef> without one
    is staff 1's (as MusicXML says)."""
    result: dict[Element, _Context] = {}
    all_staves_key, keys, clefs = 0, {}, {}
    for measure in part_el.findall("measure"):
        for el in measure:
            if el.tag == "attributes":
                for sig in el:
                    number = sig.get("number")
                    if sig.tag == "key" and _fifths(sig) is not None:
                        if number is None:
                            all_staves_key, keys = _fifths(sig), {}
                        elif number.isdigit():
                            keys[int(number)] = _fifths(sig)
                    elif sig.tag == "clef":
                        clefs[int(number) if number and number.isdigit() else 1] = _clef_of(sig)
            elif el.tag == "note" and el.find("pitch") is not None:
                staff = _staff(el)
                result[el] = _Context(keys.get(staff, all_staves_key), clefs.get(staff, TREBLE))
    return result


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
    _write_accidental(note_el, printed)


def _write_accidental(note_el: Element, printed: str | None) -> None:
    """Give a note exactly the <accidental> ``printed`` (or none); untouched when it already has it."""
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


def _chord_head(measure: Element, note_el: Element) -> Element:
    """The first note of the chord ``note_el`` belongs to (itself when it is the first)."""
    children = list(measure)
    head = note_el
    for el in reversed(children[:children.index(note_el)]):
        if head.find("chord") is None:
            break
        if el.tag == "note":
            head = el
    return head


def _chord_of(measure: Element, note_el: Element) -> list[Element]:
    """Every pitched note of the chord ``note_el`` belongs to (itself included)."""
    head = _chord_head(measure, note_el)
    return [el for el in [head, *_chord_members(measure, head)] if el.find("pitch") is not None]


def _promote(member: Element, head: Element) -> None:
    """Make the first chord member the chord's first note in place of ``head``.

    WHY its length, type and dots: the first note of a chord is what moves time on, so
    the member takes the length of the note it replaces (else every later note would
    shift), and is then drawn with that length.
    """
    member.remove(member.find("chord"))
    head_duration, duration = head.find("duration"), member.find("duration")
    if head_duration is not None and duration is not None and \
            (head_duration.text or "").strip() != (duration.text or "").strip():
        duration.text = head_duration.text
    head_type = head.find("type")
    if head_type is not None:
        for el in member.findall("type") + member.findall("dot"):
            member.remove(el)
        new_type = copy.deepcopy(head_type)
        _insert(member, new_type, _AFTER_TYPE)
        at = list(member).index(new_type) + 1
        for dot in head.findall("dot"):
            member.insert(at, copy.deepcopy(dot))
            at += 1
    _hand_over(head, member)


def _notations(note_el: Element) -> Element:
    notations = note_el.find("notations")
    if notations is None:
        notations = ET.Element("notations")
        _insert(note_el, notations, _AFTER_NOTATIONS)
    return notations


def _end_of(el: Element) -> tuple:
    return (el.tag, el.get("type"), el.get("number", "1"))


def _hand_over(src: Element, dst: Element) -> None:
    """Move ``src``'s slur and tuplet ends to ``dst`` (the note that stays in its place),
    except the ends ``dst`` already has: some exporters write a tuplet's ends on every
    chord note, and a second start would open a second tuplet."""
    has = {_end_of(e) for n in dst.findall("notations") for e in n if e.tag in _PAIRED}
    for notations in src.findall("notations"):
        for el in [c for c in notations if c.tag in _PAIRED]:
            notations.remove(el)
            if _end_of(el) not in has:
                _notations(dst).append(el)
                has.add(_end_of(el))


def _drop_pairs(part_el: Element, note_el: Element) -> None:
    """Remove the other end of every slur and tuplet ``note_el`` starts or stops."""
    notes = list(part_el.iter("note"))
    at = notes.index(note_el)
    for notations in note_el.findall("notations"):
        for el in notations:
            if el.tag not in _PAIRED or el.get("type") not in ("start", "stop"):
                continue
            number, kind = el.get("number", "1"), el.get("type")
            want = "stop" if kind == "start" else "start"
            others = notes[at + 1:] if kind == "start" else reversed(notes[:at])
            for other in others:
                end = next((e for n in other.findall("notations") for e in n
                            if e.tag == el.tag and e.get("type") == want and e.get("number", "1") == number), None)
                if end is not None:
                    _remove_notation(other, end)
                    break


def _remove_notation(note_el: Element, el: Element) -> None:
    for notations in note_el.findall("notations"):
        if el in list(notations):
            notations.remove(el)
            if len(notations) == 0:
                note_el.remove(notations)
            return


def _make_rest(note_el: Element) -> None:
    """Turn a note into a rest of the same length (duration, voice, type, dots, staff stay;
    of its notations only slur and tuplet ends, which a rest may carry)."""
    pitch = note_el.find("pitch")
    at = list(note_el).index(pitch)
    note_el.remove(pitch)
    note_el.insert(at, ET.Element("rest"))
    for tag in _NOT_ON_A_REST:
        for el in note_el.findall(tag):
            note_el.remove(el)
    for notations in note_el.findall("notations"):
        for el in [c for c in notations if c.tag not in _PAIRED]:
            notations.remove(el)
        if len(notations) == 0:
            note_el.remove(notations)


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
            copy_el = ET.SubElement(note, tag, dict(el.attrib))
            copy_el.text = el.text
    return note
