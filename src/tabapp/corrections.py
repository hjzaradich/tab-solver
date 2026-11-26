"""One correction the page asks for, checked and turned into an edit of the file.

The page sends ``{"op": ..., ...}`` (``POST /api/edit``); ``parse_correction`` checks every
field and returns a ``Correction``: which ``tabsolver.musicxml_edit`` function to run with
which arguments, the note it is about, a line for the log, and which note the page should
keep selected afterwards (``focus``). Anything malformed is a ``ValueError`` with
``INVALID``, a sentence for the player. ``Session.edit`` does the rest (all-or-nothing,
pins, history). Pure: no I/O, no state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from tabsolver.musicxml_edit import (ACCIDENTAL_CHOICES, EditResult, add_note, delete_note, move_note,
                                     set_accidental, set_clef, set_key)

from tabapp.notation import CLEFS

__all__ = ["Correction", "INVALID", "MOVE_STEPS", "parse_correction"]

INVALID = "That correction is not valid."
#: Steps a note may move in one correction: a step or an octave, up or down.
MOVE_STEPS = (-7, -1, 1, 7)
# "Add note above/below" adds a third: two diatonic steps.
_THIRD = {"above": 2, "below": -2}


@dataclass(frozen=True)
class Correction:
    """A checked correction: ``apply`` runs it on a file."""
    edit: Callable[..., EditResult]
    args: dict = field(default_factory=dict)
    note_id: int | None = None      # the note it is about (None for key and clef)
    description: str = ""           # for the log: "move note 12 by 1"
    # Which note the page keeps selected: "same" (the note, through the id map), "new"
    # (the note the edit created), "neighbour" (a note next to the deleted one, chosen by
    # the session, focused without its popover) or None (nothing: the popover closes).
    focus_on: str | None = None

    def apply(self, src: Path, dst: Path, part: int) -> EditResult:
        """Run the edit on ``src`` (part ``part``), writing ``dst``; ValueError as the edit raises."""
        args = dict(self.args)
        if self.note_id is not None:
            args["note_id"] = self.note_id
        return self.edit(src, dst, part=part, **args)

    def focus(self, result: EditResult) -> int | None:
        """The note the page should keep selected after this correction made ``result``."""
        if self.focus_on == "same":
            return result.id_map.get(self.note_id)
        if self.focus_on == "new":
            return result.new_id
        return None


def _int(value: object) -> bool:
    # type() rather than isinstance(): True is not note 1.
    return type(value) is int


def parse_correction(data: object) -> Correction:
    """Check ``data`` (the request body) and return its ``Correction``; ValueError(INVALID) else.

    Ops: ``key`` (``fifths`` -7..7), ``clef`` (``clef``: an id of ``CLEFS``), ``move``
    (``note_id``, ``steps`` in ``MOVE_STEPS``), ``accidental`` (``note_id``, ``accidental``:
    null, "sharp", "flat" or "natural"), ``delete`` (``note_id``), ``add`` (``note_id``,
    ``direction``: "above" or "below"). Exactly these keys, nothing more.
    """
    if not isinstance(data, Mapping):
        raise ValueError(INVALID)
    op, keys = data.get("op"), set(data)
    note_id = data.get("note_id")
    if op == "key" and keys == {"op", "fifths"}:
        fifths = data["fifths"]
        if _int(fifths) and -7 <= fifths <= 7:
            return Correction(set_key, {"fifths": fifths}, description=f"key {fifths}")
    elif op == "clef" and keys == {"op", "clef"}:
        clef = data["clef"]
        if isinstance(clef, str) and clef in CLEFS:
            sign, line, change = CLEFS[clef]
            return Correction(set_clef, {"sign": sign, "line": line, "octave_change": change},
                              description=f"clef {clef}")
    elif not _int(note_id):
        pass
    elif op == "move" and keys == {"op", "note_id", "steps"}:
        steps = data["steps"]
        if _int(steps) and steps in MOVE_STEPS:
            return Correction(move_note, {"steps": steps}, note_id, f"move note {note_id} by {steps}", "same")
    elif op == "accidental" and keys == {"op", "note_id", "accidental"}:
        accidental = data["accidental"]
        if accidental in ACCIDENTAL_CHOICES and not isinstance(accidental, bool):
            return Correction(set_accidental, {"accidental": accidental}, note_id,
                              f"accidental of note {note_id} to {accidental or 'none'}", "same")
    elif op == "delete" and keys == {"op", "note_id"}:
        return Correction(delete_note, {}, note_id, f"delete note {note_id}", "neighbour")
    elif op == "add" and keys == {"op", "note_id", "direction"}:
        direction = data["direction"]
        if isinstance(direction, str) and direction in _THIRD:
            return Correction(add_note, {"steps": _THIRD[direction]}, note_id,
                              f"add a note {direction} note {note_id}", "new")
    raise ValueError(INVALID)
