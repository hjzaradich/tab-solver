"""Written music symbols and the alterations they stand for.

Printed music is symbols: a notehead on a line or space, maybe an accidental in front
of it, under a clef and a key signature. The sounding alteration of a note is derived
from those. This module holds the pure rules, shared by the sheet-music view
(``tabapp.notation``: which accidental to draw) and the corrector
(``tabsolver.musicxml_edit``: which alteration a written note has after an edit):

- key signatures (``key_alterations``), clefs and staff positions (``staff_position``,
  diatonic step numbers);
- ``printed_accidentals``: the accidentals a note needs, from its alterations;
- ``derive_alters``: the alterations, from the printed accidentals.

Both directions use the usual engraving rule: per measure and per (staff, step,
octave), the alteration in force starts from the key signature in force at the note; a
printed accidental changes it for the rest of the measure on its own staff; an element
that only continues a tie prints nothing but its alteration is in force on its line for
the rest of its measure. Notes are taken in time
order within a measure (document order breaks ties). Standard library only.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Protocol, Sequence

__all__ = ["ACCIDENTAL_OF_ALTER", "ALTER_OF_ACCIDENTAL", "Clef", "STEPS", "Spelled", "TREBLE",
           "derive_alters", "diatonic", "from_diatonic", "key_alterations", "printed_accidentals",
           "staff_position", "usable_clef"]

Clef = tuple[str, int, int]  # (sign, line, octave_change), line 1 = bottom line

STEPS = "CDEFGAB"
TREBLE: Clef = ("G", 2, 0)
_SHARP_ORDER = "FCGDAEB"
_FLAT_ORDER = "BEADGCF"
# The note each clef sign marks with its line: G clef G4, F clef F3, C clef C4.
_REFERENCE = {"G": ("G", 4), "F": ("F", 3), "C": ("C", 4)}

ACCIDENTAL_OF_ALTER = {0: "natural", 1: "sharp", -1: "flat", 2: "double-sharp", -2: "double-flat"}
ALTER_OF_ACCIDENTAL = {name: alter for alter, name in ACCIDENTAL_OF_ALTER.items()}


class Spelled(Protocol):
    """A written note as these rules see it (``musicxml.WrittenNote`` is one)."""
    measure_index: int   # 0-based position of the measure it was read in
    onset: Fraction      # quarter notes from the start
    step: str            # "A".."G"
    octave: int
    alter: int
    staff: int           # 1 when the file gives none


def key_alterations(fifths: int) -> dict[str, int]:
    """Step -> alteration that the key signature ``fifths`` applies to every octave."""
    if fifths >= 0:
        return {step: 1 for step in _SHARP_ORDER[:min(fifths, 7)]}
    return {step: -1 for step in _FLAT_ORDER[:min(-fifths, 7)]}


def diatonic(step: str, octave: int) -> int:
    """The number of a written (step, octave) counted in diatonic steps from C0."""
    return octave * 7 + STEPS.index(step)


def from_diatonic(index: int) -> tuple[str, int]:
    """The (step, octave) ``index`` diatonic steps above C0 (the inverse of ``diatonic``)."""
    return STEPS[index % 7], index // 7


def usable_clef(clef: Clef | None) -> bool:
    """True for a G, F or C clef on a line of the staff (a TAB or percussion clef is not)."""
    return clef is not None and clef[0] in _REFERENCE and 1 <= clef[1] <= 5


def staff_position(step: str, octave: int, clef: Clef) -> int:
    """Diatonic staff position of a written pitch on ``clef``: 0 bottom line, 8 top line."""
    sign, line, octave_change = clef
    ref_step, ref_octave = _REFERENCE[sign]
    return diatonic(step, octave) - diatonic(ref_step, ref_octave + octave_change) + 2 * (line - 1)


def _time_order(notes: Sequence[Spelled]) -> list[int]:
    """Indexes of ``notes`` by measure, then onset; document order breaks ties (voices come
    after a <backup>, so a later voice's note can sound earlier than one before it)."""
    return sorted(range(len(notes)), key=lambda i: (notes[i].measure_index, notes[i].onset, i))


def _spot(w: Spelled) -> tuple[int, str, int]:
    # WHY the staff: in printed music an accidental holds on its own staff only, so a
    # sharp on staff 1 says nothing about the same line of staff 2.
    return (w.staff, w.step, w.octave)


def printed_accidentals(notes: Sequence[Spelled], continues: Sequence[bool],
                        keys: Sequence[int]) -> list[str | None]:
    """The accidental each note needs, worked out from its alteration.

    ``continues[i]`` is True for an element that only continues a tie; ``keys[i]`` is the
    key signature (fifths) in force at note ``i``. A note whose alteration differs from
    the one in force (on its staff, line and octave, in its measure) gets the sign for its
    own; an alteration with no sign (beyond a double sharp or flat) gets None.
    """
    result: list[str | None] = [None] * len(notes)
    in_force: dict[tuple[int, str, int], int] = {}
    current = -1
    for i in _time_order(notes):
        w = notes[i]
        if w.measure_index != current:
            current = w.measure_index
            in_force = {}
        spot = _spot(w)
        if continues[i]:  # no sign, but its alteration now holds
            in_force[spot] = w.alter
            continue
        if w.alter != in_force.get(spot, key_alterations(keys[i]).get(w.step, 0)):
            result[i] = ACCIDENTAL_OF_ALTER.get(w.alter)
            in_force[spot] = w.alter
    return result


def derive_alters(notes: Sequence[Spelled], printed: Sequence[str | None],
                  previous: Sequence[int | None], keys: Sequence[int]) -> list[int]:
    """The alteration of each note, worked out from the printed accidentals.

    ``printed[i]`` is the note's printed accidental (a name in ``ALTER_OF_ACCIDENTAL``) or
    None; ``previous[i]`` is the index of the element a tie continuation continues, else
    None; ``keys[i]`` is the key signature in force at note ``i``. A printed accidental
    gives its alteration and puts it in force for the rest of the measure on that staff,
    line and octave; a note without one takes the alteration in force (from the key
    signature if nothing else); a continuation takes the alteration of the element it
    continues, which is then in force on its line. The notes' own ``alter`` is not read,
    except for a continuation whose predecessor comes later in time (a broken file),
    which keeps its own.
    """
    result = [w.alter for w in notes]
    done: set[int] = set()
    in_force: dict[tuple[int, str, int], int] = {}
    current = -1
    for i in _time_order(notes):
        w = notes[i]
        if w.measure_index != current:
            current = w.measure_index
            in_force = {}
        spot = _spot(w)
        before = previous[i]
        if before is not None:
            alter = result[before] if before in done else w.alter
            in_force[spot] = alter
        elif printed[i] is not None:
            alter = ALTER_OF_ACCIDENTAL[printed[i]]
            in_force[spot] = alter
        else:
            alter = in_force.get(spot, key_alterations(keys[i]).get(w.step, 0))
        result[i] = alter
        done.add(i)
    return result
