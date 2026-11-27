"""What the sheet-music staff above the tab shows, decided from a part as printed.

Two steps, both done once when a document or part is loaded (never per view):

``build_notation`` turns a ``tabsolver.musicxml.Notation`` (the file as written) into
plain, JSON-ready drawing instructions: the clef, the key-signature positions for that
clef, and for every written note its staff position, notehead, stem (with where it
ends), flags, dots (and their side), accidental and tie (and which side it bends); for
every rest its row; for every measure the key in force and the signatures that start
there.

``notation_layout`` lays those onto the score's moments: which column every rest, tie
continuation and signature belongs to, the "extra" columns where only a rest or a tie
continuation begins, and the order of all columns. ``viewmodel.build_score_view`` then
only joins the layout with the solver's placements.

The layout's ``notation`` dict also carries what the correction controls offer (the key
at the start, ``KEY_CHOICES`` with their labels, which of ``CLEF_CHOICES`` the clef is).

The rules of key signatures, staff positions and derived accidentals live in
``tabsolver.written`` (shared with the corrector, ``tabsolver.musicxml_edit``).

Pure functions, no I/O; the page only turns the numbers into pixels. Staff positions
count diatonic steps: 0 is the bottom line, 4 the middle line, 8 the top line; negative
and above-8 positions need ledger lines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Mapping, Sequence

from tabsolver.musicxml import Notation, WrittenMeasure, WrittenNote
from tabsolver.render import format_beat
from tabsolver.score import Score, moments
from tabsolver.written import TREBLE as _TREBLE, Clef, printed_accidentals, staff_position, usable_clef

__all__ = ["CLEFS", "CLEF_CHOICES", "KEY_CHOICES", "NotationData", "NotationLayout", "build_notation",
           "clef_choice", "clef_view", "key_label", "key_positions", "notation_layout", "staff_position"]

# The clefs a player can choose when correcting a piece: id -> (sign, line, octave_change).
CLEFS: dict[str, Clef] = {"treble": ("G", 2, 0), "treble8": ("G", 2, -1), "bass": ("F", 4, 0)}
CLEF_CHOICES = ({"id": "treble", "label": "Treble"},
                {"id": "treble8", "label": "Treble, sounding an octave lower (guitar)"},
                {"id": "bass", "label": "Bass"})
# Major and minor key of each key signature, by fifths (-7..7).
_KEY_NAMES = {-7: ("C♭", "A♭"), -6: ("G♭", "E♭"), -5: ("D♭", "B♭"), -4: ("A♭", "F"),
              -3: ("E♭", "C"), -2: ("B♭", "G"), -1: ("F", "D"), 0: ("C", "A"), 1: ("G", "E"),
              2: ("D", "B"), 3: ("A", "F♯"), 4: ("E", "C♯"), 5: ("B", "G♯"), 6: ("F♯", "D♯"),
              7: ("C♯", "A♯")}

_ASSUMED_LABEL = "No clef in the file; treble clef assumed"
# Clefs that say nothing about pitch on a five-line staff: drawn as a treble clef, named.
_UNPITCHED_LABELS = {"TAB": "Tab clef in the file; treble clef used",
                     "PERCUSSION": "Percussion clef in the file; treble clef used"}
_CLEF_NAMES = {("G", 2): "Treble clef", ("G", 1): "French violin clef", ("F", 4): "Bass clef",
               ("F", 3): "Baritone clef", ("F", 5): "Sub-bass clef", ("C", 1): "Soprano clef",
               ("C", 2): "Mezzo-soprano clef", ("C", 3): "Alto clef", ("C", 4): "Tenor clef",
               ("C", 5): "Baritone clef"}
_FLAGS = {"eighth": 1, "16th": 2, "32nd": 3, "64th": 4}
# Key-signature positions on a treble staff (the usual engraving), and the tenor clef's
# sharps, which follow their own pattern so that none goes above the staff.
_TREBLE_SHARPS = (8, 5, 9, 6, 3, 7, 4)
_TREBLE_FLATS = (4, 7, 3, 6, 2, 5, 1)
_TENOR_SHARPS = (2, 6, 3, 7, 4, 8, 5)
_MIDDLE_LINE = 4
_STEM = 7          # a stem is 3.5 spaces long: 7 staff positions
_GRACE_STEM = 5    # a grace note's, drawn at 65 %

# The keys of a head the page gets, for a note (``notes[].notation``) and for a tie
# continuation (``moments[].tied[]``), and of a rest (``moments[].rests[]``).
NOTE_KEYS = ("position", "head", "stem", "stem_span", "stem_to", "flags", "dots", "dot_shift",
             "accidental", "tie_out", "tie_side", "grace")
TIED_KEYS = ("position", "head", "stem", "stem_span", "stem_to", "flags", "dots", "dot_shift",
             "tie_out", "tie_side")
REST_KEYS = ("kind", "dots", "row", "whole_measure", "centered")


@dataclass(frozen=True)
class NotationData:
    """Everything the page needs to draw one part's sheet music; plain JSON-ready values.

    ``heads`` has one dict per written note, in the order of ``Notation.notes``:
    ``note_id``, ``onset`` (Fraction), ``measure``, ``measure_index``, ``beat`` (Fraction),
    ``starts`` (True for the element that starts its note; False for one that only
    continues a tie), and the drawing keys ``NOTE_KEYS``. ``rests``: ``onset``,
    ``measure``, ``measure_index``, ``beat`` and ``REST_KEYS``. ``measures``: ``number``,
    ``onset``, ``length`` (Fractions), ``key``, ``key_change``, ``time``.
    """
    clef: dict
    key_positions: dict
    heads: tuple[dict, ...]
    rests: tuple[dict, ...]
    measures: tuple[dict, ...]


@dataclass(frozen=True)
class NotationLayout:
    """The sheet music laid onto a score's moments; built once per document and part.

    ``notation`` is ``score.notation`` of the view. ``columns`` lists every column in
    order: ``(moment_index, extras)`` where ``moment_index`` is the solver moment shown
    there, or None for an extra column, and ``extras`` holds the column's ``extra``,
    ``key``, ``key_change``, ``time``, ``rests`` and ``tied`` (an extra column also its
    ``measure``, ``beat`` and ``onset``). ``notes`` maps a note id to its
    ``notes[].notation``. ``moment_ids`` (the starting note ids of each solver moment)
    lets the view check that the layout still fits the score it is joined with.
    ``uneven_bars`` (measure number -> ``tabapp.barcheck.UnevenBar``) are the bars that do
    not add up to their time signature; the session fills it in and shows it for scans.
    """
    notation: dict
    columns: tuple[tuple[int | None, dict], ...]
    notes: dict[int, dict]
    moment_ids: tuple[tuple[int, ...], ...]
    uneven_bars: Mapping[str, object] = field(default_factory=dict)


def _first_clef(measures: Sequence[WrittenMeasure]) -> Clef | None:
    """The piece's first usable staff-1 clef; later clef changes are not drawn (first version)."""
    return next((m.clef for m in measures if usable_clef(m.clef)), None)


def clef_view(measures: Sequence[WrittenMeasure]) -> dict:
    """The clef to draw on every system: the first one in the piece, else a treble clef.

    ``ottava`` (-1, 0 or 1) asks for a small 8 below or above the clef: the music sounds
    an octave lower or higher than written (guitar and bass-guitar music: -1).
    """
    clef = _first_clef(measures)
    if clef is None:
        unpitched = next((m.clef[0] for m in measures if m.clef and m.clef[0] in _UNPITCHED_LABELS), None)
        label = _UNPITCHED_LABELS.get(unpitched, _ASSUMED_LABEL)
        return {"sign": "G", "line": 2, "octave_change": 0, "assumed": True, "label": label, "ottava": 0}
    sign, line, change = clef
    label = _CLEF_NAMES.get((sign, line), f"{sign} clef on line {line}")
    if change < 0:
        label += ", sounding an octave lower" if change == -1 else f", sounding {-change} octaves lower"
    elif change > 0:
        label += ", sounding an octave higher" if change == 1 else f", sounding {change} octaves higher"
    return {"sign": sign, "line": line, "octave_change": change, "assumed": False, "label": label,
            "ottava": max(-1, min(1, change))}


def key_label(fifths: int) -> str:
    """Words for a key signature: ``3 sharps (A major / F♯ minor)``."""
    major, minor = _KEY_NAMES[fifths]
    if fifths == 0:
        count = "No sharps or flats"
    else:
        n = abs(fifths)
        count = f"{n} {'sharp' if fifths > 0 else 'flat'}{'s' if n > 1 else ''}"
    return f"{count} ({major} major / {minor} minor)"


KEY_CHOICES = tuple({"fifths": f, "label": key_label(f)} for f in range(-7, 8))


def clef_choice(clef: dict) -> str:
    """Which of ``CLEF_CHOICES`` the drawn clef (``clef_view``) is, or ``"other"``; a clef the
    file does not have (assumed) is "other" too, so choosing one writes it into the file."""
    if clef["assumed"]:
        return "other"
    drawn = (clef["sign"], clef["line"], clef["octave_change"])
    return next((name for name, c in CLEFS.items() if c == drawn), "other")


def key_positions(clef: Clef) -> dict:
    """Staff positions of the sharps and flats of a key signature on ``clef``, in order."""
    # The treble pattern moved by the clef's offset, folded so it stays near the staff.
    offset = (staff_position("F", 5, clef) - staff_position("F", 5, _TREBLE)) % 7
    if offset > 3:
        offset -= 7
    if offset == 1:  # the tenor clef: its sharps have their own pattern
        sharps = list(_TENOR_SHARPS)
    else:
        sharps = [p + offset if p + offset <= 10 else p + offset - 7 for p in _TREBLE_SHARPS]
    flats = [p + offset if p + offset <= 10 else p + offset - 7 for p in _TREBLE_FLATS]
    return {"sharps": sharps, "flats": flats}


def _voice_order(voice: str) -> tuple:
    # Numeric voices sort as numbers ("9" before "10"); anything else after them, as text.
    return (0, int(voice), "") if voice.isdigit() else (1, 0, voice)


def build_notation(notation: Notation) -> NotationData:
    """Every drawing decision for ``notation``: clef, key positions, heads, rests, measures."""
    clef = _first_clef(notation.measures) or _TREBLE

    # Voices per measure decide stems (two voices: first up, the rest down) and rest rows.
    voices: dict[int, set[str]] = {}
    for item in [*notation.notes, *notation.rests]:
        voices.setdefault(item.measure_index, set()).add(item.voice)
    first_voice = {m: min(vs, key=_voice_order) for m, vs in voices.items() if len(vs) > 1}

    measures = _measure_views(notation.measures)
    positions = [staff_position(w.step, w.octave, clef) for w in notation.notes]
    stems, spans, ends = _stems(notation.notes, positions, first_voice)
    accidentals = _accidentals(notation, measures)

    heads = []
    for i, w in enumerate(notation.notes):
        position, stem = positions[i], stems[i]
        heads.append({
            "note_id": w.note_id, "onset": w.onset, "measure": w.measure,
            "measure_index": w.measure_index, "beat": w.beat,
            # Element i starts its note when the note's id is its own index (ids are the
            # index of a chain's first element among the part's pitched notes).
            "starts": w.note_id == i,
            "position": position,
            "head": "filled" if w.grace else ("whole" if w.kind == "whole" else
                                              "half" if w.kind == "half" else "filled"),
            "stem": stem,
            "stem_span": spans[i],
            "stem_to": ends[i],
            "flags": 1 if w.grace else _FLAGS.get(w.kind, 0),
            "dots": 0 if w.grace else w.dots,
            # A dot sits in a space: a head on a line (even position) moves it up one.
            "dot_shift": 1 if position % 2 == 0 else 0,
            "accidental": accidentals[i],
            "tie_out": w.tie_start,
            # Ties bend away from the stem; without one, away from the middle of the staff.
            "tie_side": ("under" if stem == "up" else "over" if stem == "down"
                         else "under" if position < _MIDDLE_LINE else "over"),
            "grace": w.grace,
        })

    rests = []
    for r in notation.rests:
        m = r.measure_index
        if m in first_voice:
            row = "upper" if r.voice == first_voice[m] else "lower"
        else:
            row = "middle"
        rests.append({"onset": r.onset, "measure": r.measure, "measure_index": m, "beat": r.beat,
                      "kind": r.kind, "dots": r.dots, "row": row, "whole_measure": r.whole_measure,
                      # A whole-bar rest stands in the middle of its bar, not in a column.
                      "centered": r.whole_measure})

    return NotationData(clef_view(notation.measures), key_positions(clef), tuple(heads),
                        tuple(rests), tuple(measures))


def _measure_views(measures: Sequence[WrittenMeasure]) -> list[dict]:
    """Per measure: the key in force (0 before any), whether a key starts there, its time."""
    views = []
    key = 0
    for i, m in enumerate(measures):
        if m.key is not None:
            key = m.key
        views.append({"number": m.number, "onset": m.onset, "length": m.length, "key": key,
                      # The first measure always shows its key (possibly none: C major).
                      "key_change": i == 0 or m.key is not None,
                      "time": list(m.time) if m.time is not None else None})
    return views


def _stems(notes: Sequence[WrittenNote], positions: list[int], first_voice: dict[int, str]
           ) -> tuple[list[str | None], list[int | None], list[int | None]]:
    """Stem direction, stem span and stem end (a staff position) per written note.

    The notes of one chord (same measure, onset, voice and note value) share one stem.
    Grace notes never do: the solver gives every grace note a column of its own. The
    direction: the file's, if any note of the chord gives one; else up for grace notes;
    else, in a measure with several voices, up for the first voice and down for the
    others; else away from the head furthest from the middle line (equally far: down).
    The note at the stem's root draws it, with ``stem_span`` = how many positions it
    passes over the other heads and ``stem_to`` = where it ends: 7 positions (5 for a
    grace note) past the chord's far head, and at least at the middle line, as in
    printed music. The other heads get None for both. Whole notes have no stem.
    """
    groups: dict[tuple, list[int]] = {}
    for i, w in enumerate(notes):
        key = ("grace", i) if w.grace else (w.measure_index, w.onset, w.voice, w.kind, w.dots)
        groups.setdefault(key, []).append(i)
    stems: list[str | None] = [None] * len(notes)
    spans: list[int | None] = [None] * len(notes)
    ends: list[int | None] = [None] * len(notes)
    for members in groups.values():
        first = notes[members[0]]
        if first.kind == "whole" and not first.grace:
            continue
        given = next((notes[i].stem for i in members if notes[i].stem is not None), None)
        ordered = sorted(members, key=lambda i: positions[i])
        low, high = positions[ordered[0]], positions[ordered[-1]]
        if given is not None:
            direction = given
        elif first.grace:
            direction = "up"  # printed music puts grace-note stems up, whatever the pitch
        elif first.measure_index in first_voice:
            direction = "up" if first.voice == first_voice[first.measure_index] else "down"
        else:
            direction = "up" if _MIDDLE_LINE - low > high - _MIDDLE_LINE else "down"
        for i in members:
            stems[i] = direction
        length = _GRACE_STEM if first.grace else _STEM
        if direction == "up":
            root, end = ordered[0], high + length
            if not first.grace:
                end = max(end, _MIDDLE_LINE)
        else:
            root, end = ordered[-1], low - length
            if not first.grace:
                end = min(end, _MIDDLE_LINE)
        spans[root] = high - low
        ends[root] = end
    return stems, spans, ends


def _accidentals(notation: Notation, measures: list[dict]) -> list[str | None]:
    """The accidental to draw before each written note.

    A file that prints accidentals is followed exactly. Otherwise they are derived with
    ``tabsolver.written.printed_accidentals`` (the key signature, then the accidentals
    earlier in the bar per step and octave; a tie continuation gets no sign but keeps
    its alteration in force, so a plain F after an F# tied over the bar line shows a
    natural).
    """
    notes = notation.notes
    if notation.has_printed_accidentals:
        return [w.accidental for w in notes]
    # Element i continues a tie when its note's id is not its own index.
    continues = [w.note_id != i for i, w in enumerate(notes)]
    keys = [measures[w.measure_index]["key"] if w.measure_index < len(measures) else 0 for w in notes]
    return printed_accidentals(notes, continues, keys)


# ---------------------------------------------------------------- columns

def notation_layout(score: Score, data: NotationData) -> NotationLayout:
    """Lay ``data`` onto ``score``'s moments: every column's rests, tie continuations and
    signatures, the extra columns, and the order of all columns (see ``_column_order``).

    Linear in the size of the piece. Built once per document and part; the view only
    joins it with the placements.
    """
    all_moments = moments(score)
    starting = {h["note_id"]: h for h in data.heads if h["starts"]}

    # Columns as [order key, moment index or None, measure index, extras].
    columns: list[list] = []
    main_at: dict[Fraction, list] = {}
    previous_measure = 0
    for m in all_moments:
        grace = all(score.by_id(i).grace for i in m.starting)
        head = starting.get(min(m.starting))
        measure = head["measure_index"] if head is not None else previous_measure
        previous_measure = measure
        column = [(m.onset, 1 if grace else 2, m.index), m.index, measure, _empty_extras(False)]
        columns.append(column)
        if not grace:
            main_at[m.onset] = column

    extras_at: dict[Fraction, list] = {}

    def column_at(item: dict) -> list:
        onset = item["onset"]
        if onset in main_at:
            return main_at[onset]
        if onset not in extras_at:
            extras = _empty_extras(True)
            extras.update(measure=item["measure"], beat=format_beat(item["beat"]), onset=float(onset))
            extras_at[onset] = [(onset, 3, 0), None, item["measure_index"], extras]
        return extras_at[onset]

    for rest in data.rests:
        column = column_at(rest)
        column[3]["rests"].append({k: rest[k] for k in REST_KEYS})
        if column[1] is None:
            column[0] = (column[0][0], 0, 0)  # a rest starts here: before any grace moment
    for head in data.heads:
        if not head["starts"]:
            column_at(head)[3]["tied"].append({k: head[k] for k in TIED_KEYS})

    ordered = sorted(columns + list(extras_at.values()), key=lambda c: c[0])
    _mark_signatures(ordered, data.measures)
    return NotationLayout(
        notation={"clef": dict(data.clef),
                  "key_positions": {k: list(v) for k, v in data.key_positions.items()},
                  # What the correction controls show: the key at the start, the clef choice.
                  "key": data.measures[0]["key"] if data.measures else 0,
                  "key_choices": [dict(c) for c in KEY_CHOICES],
                  "clef_choice": clef_choice(data.clef),
                  "clef_choices": [dict(c) for c in CLEF_CHOICES]},
        columns=tuple((c[1], c[3]) for c in ordered),
        notes={nid: {k: h[k] for k in NOTE_KEYS} for nid, h in starting.items()},
        moment_ids=tuple(m.starting for m in all_moments))


def _empty_extras(extra: bool) -> dict:
    return {"extra": extra, "key": 0, "key_change": False, "time": None, "rests": [], "tied": []}


def _mark_signatures(columns: list[list], measures: Sequence[dict]) -> None:
    """Set ``key`` on every column, and ``key_change``/``time`` on the first column of a measure.

    Order of columns at one onset: an extra column holding a rest, then grace-note
    moments, then the main moment, then an extra column holding only tie continuations.
    WHY: a rest takes the beat itself while a grace note leads into what follows; a tie
    continuation sounds with the beat the grace note leads into. A measure without any
    column passes its key change and time signature on to the next column.
    """
    if not measures:
        return
    seen = -1
    for column in columns:
        index = min(column[2], len(measures) - 1)
        extras = column[3]
        extras["key"] = measures[index]["key"]
        if index <= seen:
            continue
        key_change, time = False, None
        for skipped in measures[seen + 1:index + 1]:
            key_change = key_change or skipped["key_change"]
            time = skipped["time"] or time
        extras["key_change"], extras["time"] = key_change, time
        seen = index
