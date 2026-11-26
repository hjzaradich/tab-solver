"""``tabapp.notation``: every drawing decision for the sheet music, made from a ``Notation``."""

from fractions import Fraction
from pathlib import Path

import pytest
from helpers import xml_note as n, xml_rest as r, xml_score

from tabsolver.musicxml import Notation, WrittenMeasure, WrittenNote, read_notation

from tabapp.notation import NotationData, build_notation, clef_view, key_positions, staff_position

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
BACKUP = "<backup><duration>{}</duration></backup>"
TREBLE = ("G", 2, 0)


def build(tmp_path, measures, attrs="<divisions>1</divisions>") -> NotationData:
    p = tmp_path / "n.musicxml"
    p.write_text(xml_score(measures, attrs), encoding="utf-8")
    return build_notation(read_notation(p))


def treble(extra=""):
    return f"<divisions>1</divisions><clef><sign>G</sign><line>2</line></clef>{extra}"


# --- staff positions ---

@pytest.mark.parametrize("step, octave, position", [
    ("E", 4, 0), ("B", 4, 4), ("F", 5, 8), ("C", 4, -2), ("A", 5, 10), ("G", 4, 2),
])
def test_treble_positions(step, octave, position):
    assert staff_position(step, octave, TREBLE) == position


@pytest.mark.parametrize("clef, step, octave, position", [
    (("F", 4, 0), "G", 2, 0), (("F", 4, 0), "D", 3, 4), (("F", 4, 0), "A", 3, 8),
    (("F", 4, 0), "C", 4, 10), (("C", 3, 0), "F", 3, 0), (("C", 3, 0), "C", 4, 4),
    (("C", 4, 0), "C", 4, 6), (("C", 4, 0), "D", 3, 0),
    (("G", 2, -1), "E", 3, 0), (("G", 2, -1), "B", 3, 4), (("G", 1, 0), "G", 4, 0),
])
def test_other_clef_positions(clef, step, octave, position):
    assert staff_position(step, octave, clef) == position


# --- clef ---

@pytest.mark.parametrize("clef, label", [
    (("G", 2, 0), "Treble clef"),
    (("G", 2, -1), "Treble clef, sounding an octave lower"),
    (("G", 2, 1), "Treble clef, sounding an octave higher"),
    (("F", 4, 0), "Bass clef"),
    (("F", 4, -1), "Bass clef, sounding an octave lower"),
    (("C", 3, 0), "Alto clef"),
    (("C", 4, 0), "Tenor clef"),
    (("C", 1, 0), "Soprano clef"),
    (("G", 1, 0), "French violin clef"),
])
def test_clef_labels(clef, label):
    measures = (WrittenMeasure("1", Fraction(0), Fraction(4), 0, None, clef),)
    view = clef_view(measures)
    assert view == {"sign": clef[0], "line": clef[1], "octave_change": clef[2], "assumed": False,
                    "label": label, "ottava": max(-1, min(1, clef[2]))}


def test_first_clef_of_the_piece_wins():
    measures = (WrittenMeasure("1", Fraction(0), Fraction(4), None, None, None),
                WrittenMeasure("2", Fraction(4), Fraction(4), None, None, ("F", 4, 0)),
                WrittenMeasure("3", Fraction(8), Fraction(4), None, None, ("G", 2, 0)))
    assert clef_view(measures)["label"] == "Bass clef"


@pytest.mark.parametrize("clef, label", [
    (None, "No clef in the file; treble clef assumed"),
    (("PERCUSSION", 2, 0), "Percussion clef in the file; treble clef used"),
    (("TAB", 5, 0), "Tab clef in the file; treble clef used"),
])
def test_assumed_treble_clef(clef, label):
    measures = (WrittenMeasure("1", Fraction(0), Fraction(4), None, None, clef),)
    assert clef_view(measures) == {"sign": "G", "line": 2, "octave_change": 0, "assumed": True,
                                   "label": label, "ottava": 0}


def test_a_real_clef_after_a_tab_clef_wins():
    measures = (WrittenMeasure("1", Fraction(0), Fraction(4), None, None, ("TAB", 5, 0)),
                WrittenMeasure("2", Fraction(4), Fraction(4), None, None, ("F", 4, -1)))
    view = clef_view(measures)
    assert (view["label"], view["assumed"], view["ottava"]) == (
        "Bass clef, sounding an octave lower", False, -1)


def test_key_positions_per_clef():
    assert key_positions(("G", 2, 0)) == {"sharps": [8, 5, 9, 6, 3, 7, 4], "flats": [4, 7, 3, 6, 2, 5, 1]}
    assert key_positions(("G", 2, -1)) == key_positions(("G", 2, 0))
    assert key_positions(("F", 4, 0)) == {"sharps": [6, 3, 7, 4, 1, 5, 2], "flats": [2, 5, 1, 4, 0, 3, -1]}
    assert key_positions(("C", 3, 0)) == {"sharps": [7, 4, 8, 5, 2, 6, 3], "flats": [3, 6, 2, 5, 1, 4, 0]}
    assert key_positions(("C", 4, 0)) == {"sharps": [2, 6, 3, 7, 4, 8, 5], "flats": [5, 8, 4, 7, 3, 6, 2]}


# --- heads, flags, dots, grace ---

def test_heads_and_flags(tmp_path):
    body = (n("C", 5, 16, type_="whole") + n("C", 5, 8, type_="half") + n("C", 5, 4, type_="quarter")
            + n("C", 5, 2, type_="eighth") + n("C", 5, 1, type_="16th"))
    data = build(tmp_path, [body], treble().replace("<divisions>1", "<divisions>4"))
    assert [(h["head"], h["flags"]) for h in data.heads] == [
        ("whole", 0), ("half", 0), ("filled", 0), ("filled", 1), ("filled", 2)]
    assert data.heads[0]["stem"] is None and data.heads[0]["stem_span"] is None


def test_32nd_and_64th_flags(tmp_path):
    body = n("C", 5, 1, type_="32nd") + n("C", 5, 1, type_="64th")
    assert [h["flags"] for h in build(tmp_path, [body], treble()).heads] == [3, 4]


def test_dots(tmp_path):
    data = build(tmp_path, [n("C", 5, 3, type_="half", dots=1)], treble())
    assert data.heads[0]["dots"] == 1


def test_grace_note_is_a_small_filled_head_with_one_flag(tmp_path):
    data = build(tmp_path, [n("D", 5, grace=True, type_="16th") + n("E", 5)], treble())
    grace = data.heads[0]
    assert (grace["head"], grace["flags"], grace["grace"]) == ("filled", 1, True)
    assert data.heads[1]["grace"] is False
    # As printed, a grace note's stem goes up unless the file says otherwise.
    assert (grace["position"], grace["stem"], data.heads[1]["stem"]) == (6, "up", "down")
    data = build(tmp_path, [n("D", 5, grace=True, stem="down") + n("E", 5)], treble())
    assert data.heads[0]["stem"] == "down"


# --- stems ---

def test_stem_from_the_file_wins(tmp_path):
    data = build(tmp_path, [n("C", 4, stem="down") + n("A", 5, stem="up")], treble())
    assert [h["stem"] for h in data.heads] == ["down", "up"]


def test_stem_by_position(tmp_path):
    data = build(tmp_path, [n("A", 4) + n("B", 4) + n("C", 5) + n("C", 4)], treble())
    assert [(h["position"], h["stem"]) for h in data.heads] == [
        (3, "up"), (4, "down"), (5, "down"), (-2, "up")]


def test_stem_by_voice(tmp_path):
    body = n("C", 4) + BACKUP.format(1) + n("A", 5, voice=2) + BACKUP.format(1) + r(1, voice=10)
    data = build(tmp_path, [body], treble())
    assert [h["stem"] for h in data.heads] == ["up", "down"]


def test_voices_sort_numerically():
    measures = (WrittenMeasure("1", Fraction(0), Fraction(1), None, None, TREBLE),)
    notes = tuple(WrittenNote(i, Fraction(0), Fraction(1), "1", Fraction(1), "C", 0, 5, "quarter", 0,
                              voice, 1, None, None, False, False, False, 0)
                  for i, voice in enumerate(["10", "9"]))
    data = build_notation(Notation(notes, (), measures, False))
    assert [h["stem"] for h in data.heads] == ["down", "up"]


def test_a_chord_shares_one_stem(tmp_path):
    # C4 E4 G4 C5 E5 (positions -2 .. 7): C4 is furthest from the middle line, so the one stem
    # goes up from C4, past every other head; only C4 draws it.
    body = (n("C", 4, 2) + n("E", 4, 2, chord=True) + n("G", 4, 2, chord=True)
            + n("C", 5, 2, chord=True) + n("E", 5, 2, chord=True))
    data = build(tmp_path, [body], treble())
    assert [h["stem"] for h in data.heads] == ["up"] * 5
    assert [h["stem_span"] for h in data.heads] == [9, None, None, None, None]
    # Equally far above and below: the stem goes down, drawn from the top note.
    data = build(tmp_path, [n("C", 4) + n("A", 5, chord=True)], treble())
    assert [(h["stem"], h["stem_span"]) for h in data.heads] == [("down", None), ("down", 12)]
    # Lower chord: the stem goes up from the lowest head.
    body = n("C", 4, 1, type_="eighth") + n("G", 4, 1, chord=True, type_="eighth")
    data = build(tmp_path, [body], treble())
    assert [(h["stem"], h["stem_span"], h["flags"]) for h in data.heads] == [
        ("up", 4, 1), ("up", None, 1)]


def test_single_note_has_a_stem_span_of_zero(tmp_path):
    assert build(tmp_path, [n("C", 5)], treble()).heads[0]["stem_span"] == 0


# --- accidentals ---

def three_sharps(extra=""):
    return treble("<key><fifths>3</fifths></key>" + extra)


def test_derived_accidentals_follow_the_key_and_the_bar(tmp_path):
    body = n("C", 5, alter=1) + n("C", 5) + n("C", 5) + n("C", 5, alter=1)
    data = build(tmp_path, [body, n("C", 5, alter=1) + n("C", 4)], three_sharps())
    # C# is in the key; C natural needs a natural, which lasts for the bar; C# then needs a sharp.
    assert [h["accidental"] for h in data.heads] == [None, "natural", None, "sharp", None, "natural"]


def test_derived_accidentals_per_octave(tmp_path):
    data = build(tmp_path, [n("F", 4, alter=1) + n("F", 5) + n("F", 4, alter=1)], treble())
    assert [h["accidental"] for h in data.heads] == ["sharp", None, None]


@pytest.mark.parametrize("alter, accidental", [(2, "double-sharp"), (-2, "double-flat"), (-1, "flat")])
def test_derived_double_accidentals(tmp_path, alter, accidental):
    assert build(tmp_path, [n("D", 5, alter=alter)], treble()).heads[0]["accidental"] == accidental


def test_flat_keys(tmp_path):
    data = build(tmp_path, [n("B", 4, alter=-1) + n("B", 4) + n("E", 5, alter=-1)],
                 treble("<key><fifths>-1</fifths></key>"))
    assert [h["accidental"] for h in data.heads] == [None, "natural", "flat"]


def test_tie_continuation_gets_no_accidental(tmp_path):
    # The F# tied over the bar line keeps F# in force on that line for the rest of bar 2.
    data = build(tmp_path, [n("F", 4, 4, alter=1, tie="start"), n("F", 4, 2, alter=1, tie="stop")
                            + n("F", 4, 2, alter=1)], treble())
    assert [h["accidental"] for h in data.heads] == ["sharp", None, None]


def test_courtesy_natural_after_a_tie_over_the_bar_line(tmp_path):
    data = build(tmp_path, [n("F", 4, 4, alter=1, tie="start"), n("F", 4, 2, alter=1, tie="stop")
                            + n("F", 4, 2)], treble())
    assert [h["accidental"] for h in data.heads] == ["sharp", None, "natural"]


def test_grace_note_at_the_end_of_a_bar_keeps_its_own_bar(tmp_path):
    # Bar 1 in C ends with a B4 grace note; bar 2 changes to one flat. The grace note's
    # onset is bar 2's start, but it is read in bar 1: B natural, no sign.
    change = "<attributes><key><fifths>-1</fifths></key></attributes>"
    data = build(tmp_path, [n("C", 5, 4) + n("B", 4, grace=True), change + n("B", 4, 4, alter=-1)],
                 treble("<key><fifths>0</fifths></key>"))
    assert [h["accidental"] for h in data.heads] == [None, None, None]
    assert [h["measure_index"] for h in data.heads] == [0, 0, 1]


def test_derived_accidentals_hold_on_their_own_staff(tmp_path):
    # Staff 1 C#4 (alter 1, sign derived), then staff 2 C4 natural: on another staff it needs
    # no natural; the C#4 later on staff 1 needs no new sharp.
    attrs = "<divisions>1</divisions><staves>2</staves><clef><sign>G</sign><line>2</line></clef>"
    body = (n("C", 4, alter=1, staff=1) + n("D", 4, staff=1) + n("C", 4, alter=1, staff=1)
            + BACKUP.format(3) + r(1, voice=2, staff=2) + n("C", 4, voice=2, staff=2) + r(1, voice=2, staff=2))
    data = build(tmp_path, [body], attrs)
    assert [h["accidental"] for h in data.heads] == ["sharp", None, None, None]


def test_printed_accidentals_are_used_exactly(tmp_path):
    body = n("C", 5, alter=1) + n("C", 5, alter=1, accidental="sharp") + n("C", 5, accidental="natural")
    data = build(tmp_path, [body], treble())
    assert [h["accidental"] for h in data.heads] == [None, "sharp", "natural"]


def test_key_change_resets_the_accidentals(tmp_path):
    change = "<attributes><key><fifths>-1</fifths></key></attributes>"
    data = build(tmp_path, [n("B", 4, alter=-1), change + n("B", 4, alter=-1)], treble())
    assert [h["accidental"] for h in data.heads] == ["flat", None]


# --- ties ---

def test_tie_out_and_continuations(tmp_path):
    data = build(tmp_path, [n("C", 5, 4, tie="start"), n("C", 5, 2, tie="stop") + n("D", 5, 2)], treble())
    assert [(h["note_id"], h["starts"], h["tie_out"]) for h in data.heads] == [
        (0, True, True), (0, False, False), (2, True, False)]


# --- rests ---

def test_rest_rows(tmp_path):
    one_voice = r(2) + n("C", 5, 2)
    two_voices = n("C", 5, 2) + r(2) + BACKUP.format(4) + r(4, voice=2)
    data = build(tmp_path, [one_voice, two_voices], treble())
    assert [(x["measure"], x["row"], x["whole_measure"]) for x in data.rests] == [
        ("1", "middle", False), ("2", "upper", False), ("2", "lower", True)]
    assert set(data.rests[0]) == {"onset", "measure", "measure_index", "beat", "kind", "dots", "row",
                                "whole_measure", "centered"}


# --- measures ---

def test_measure_keys_and_times(tmp_path):
    change = "<attributes><key><fifths>2</fifths></key></attributes>"
    time = "<attributes><time><beats>3</beats><beat-type>4</beat-type></time></attributes>"
    data = build(tmp_path, [n("C", 5, 4), n("C", 5, 4), change + n("C", 5, 4), time + n("C", 5, 3)],
                 treble("<time><beats>4</beats><beat-type>4</beat-type></time>"))
    assert [(m["key"], m["key_change"], m["time"]) for m in data.measures] == [
        (0, True, [4, 4]), (0, False, None), (2, True, None), (2, False, [3, 4])]


def test_study():
    data = build_notation(read_notation(STUDY))
    assert data.clef["label"] == "Treble clef"
    assert len(data.heads) == 16
    low_f = data.heads[4]
    assert (low_f["position"], low_f["head"], low_f["stem"]) == (-6, "whole", None)
    # Bar 1 has two voices: the melody's stems go up, voice 2's whole note has none.
    assert [h["stem"] for h in data.heads[:4]] == ["up"] * 4
    assert [(x["measure"], x["row"]) for x in data.rests] == [("3", "middle"), ("4", "upper")]



# --- grace notes: one stem each, as each gets its own column ---

def test_two_grace_notes_each_have_their_own_stem(tmp_path):
    body = n("C", 5, 2) + n("D", 5, grace=True) + n("E", 5, grace=True) + n("F", 5, 2)
    data = build(tmp_path, [body], treble())
    assert [(h["position"], h["grace"], h["stem"], h["stem_span"], h["flags"]) for h in data.heads] == [
        (5, False, "down", 0, 0), (6, True, "up", 0, 1), (7, True, "up", 0, 1), (8, False, "down", 0, 0)]


def test_grace_chord_notes_each_have_their_own_stem(tmp_path):
    body = n("D", 5, grace=True) + n("F", 5, grace=True, chord=True) + n("E", 5, 4)
    data = build(tmp_path, [body], treble())
    assert [(h["stem"], h["stem_span"]) for h in data.heads[:2]] == [("up", 0), ("up", 0)]


# --- placement details decided in Python ---

def test_dot_shift(tmp_path):
    # A head on a line puts its dot in the space above; a head in a space keeps it there.
    data = build(tmp_path, [n("B", 4, 3, type_="half", dots=1) + n("C", 5, 1, type_="quarter")], treble())
    assert [h["dot_shift"] for h in data.heads] == [1, 0]


def test_tie_side(tmp_path):
    # Ties bend away from the stem: under an up stem, over a down stem; a whole note low on
    # the staff ties under, high on the staff over.
    body = n("C", 4, 1, tie="start") + n("C", 4, 1, tie="stop") + n("A", 5, 1, tie="start") + n("A", 5, 1, tie="stop")
    data = build(tmp_path, [body, n("D", 4, 4, tie="start"), n("D", 4, 4, tie="stop")], treble())
    assert [h["tie_side"] for h in data.heads] == ["under", "under", "over", "over", "under", "under"]


def test_stem_to(tmp_path):
    body = (n("E", 5) + n("A", 3) + n("C", 6)
            + n("C", 4) + n("E", 4, chord=True) + n("D", 5, grace=True) + n("D", 5))
    data = build(tmp_path, [body], treble())
    # Three and a half spaces from the head (7 positions); a stem always reaches the middle
    # line; a chord's stem passes its other heads; a grace note's stem is 5 positions.
    assert [h["stem_to"] for h in data.heads] == [0, 4, 4, 7, None, 11, -1]


def test_whole_bar_rest_is_centred(tmp_path):
    data = build(tmp_path, [r(4), r(1) + n("C", 5, 3)], treble())
    assert [(x["whole_measure"], x["centered"]) for x in data.rests] == [(True, True), (False, False)]
