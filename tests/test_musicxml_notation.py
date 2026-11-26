"""``read_notation``: the part as printed (spelling, note values, rests, signatures)."""

from fractions import Fraction
from pathlib import Path

import pytest
from helpers import xml_note as n, xml_rest as r, xml_score

from tabsolver.musicxml import (Notation, WrittenMeasure, WrittenNote, WrittenRest, read_notation,
                                read_score)

STUDY = Path(__file__).parent / "fixtures" / "study.musicxml"
BACKUP = "<backup><duration>{}</duration></backup>"


def load(tmp_path, text, **kw) -> Notation:
    p = tmp_path / "s.musicxml"
    p.write_text(text, encoding="utf-8")
    return read_notation(p, **kw)


def chain_ids(tmp_path, text):
    """note_id of every written note, and the ids read_score gives, for the same file."""
    p = tmp_path / "ids.musicxml"
    p.write_text(text, encoding="utf-8")
    return [w.note_id for w in read_notation(p).notes], read_score(p)


def test_types_dataclasses_are_frozen(tmp_path):
    notation = load(tmp_path, xml_score([n("C", 4, type_="quarter")]))
    assert isinstance(notation.notes[0], WrittenNote)
    with pytest.raises(AttributeError):
        notation.notes[0].step = "D"


def test_written_note_fields(tmp_path):
    body = n("F", 4, 2, alter=1, type_="half", stem="down", accidental="sharp", staff=1, voice=3)
    w = load(tmp_path, xml_score([body], "<divisions>1</divisions>")).notes[0]
    assert (w.note_id, w.onset, w.duration, w.measure, w.beat) == (0, 0, 2, "1", 1)
    assert (w.step, w.alter, w.octave, w.kind, w.dots) == ("F", 1, 4, "half", 0)
    assert (w.voice, w.staff, w.stem, w.accidental, w.grace) == ("3", 1, "down", "sharp", False)
    assert (w.tie_start, w.tie_stop) == (False, False)


def test_defaults_when_the_file_says_nothing(tmp_path):
    body = "<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>"
    w = load(tmp_path, xml_score([body])).notes[0]
    assert (w.voice, w.staff, w.stem, w.accidental, w.kind) == ("", 1, None, None, "quarter")


def test_kinds_from_type_and_dots(tmp_path):
    body = (n("C", 4, 4, type_="whole") + n("C", 4, 3, type_="half", dots=1)
            + n("C", 4, 1, type_="eighth") + n("C", 4, 1, type_="16th", dots=2))
    notes = load(tmp_path, xml_score([body], "<divisions>2</divisions>")).notes
    assert [(w.kind, w.dots) for w in notes] == [("whole", 0), ("half", 1), ("eighth", 0), ("16th", 2)]


@pytest.mark.parametrize("divisions, dur, kind, dots", [
    (1, 4, "whole", 0), (1, 2, "half", 0), (1, 1, "quarter", 0), (2, 1, "eighth", 0),
    (4, 1, "16th", 0), (8, 1, "32nd", 0), (16, 1, "64th", 0),
    (2, 3, "quarter", 1), (4, 7, "quarter", 2), (1, 3, "half", 1), (1, 6, "whole", 1),
    (4, 5, "quarter", 0),      # 1.25 quarters: the nearest value not longer, no dots
    (1, 5, "whole", 0),        # 5 quarters
    (32, 1, "64th", 0),        # shorter than a 64th
])
def test_kind_derived_from_duration(tmp_path, divisions, dur, kind, dots):
    body = f"<note><pitch><step>C</step><octave>4</octave></pitch><duration>{dur}</duration></note>"
    w = load(tmp_path, xml_score([body], f"<divisions>{divisions}</divisions>")).notes[0]
    assert (w.kind, w.dots) == (kind, dots)


def test_unknown_type_is_derived_from_the_duration(tmp_path):
    w = load(tmp_path, xml_score([n("C", 4, 2, type_="breve")])).notes[0]
    assert w.kind == "half"


def test_grace_note_without_type_is_an_eighth(tmp_path):
    notes = load(tmp_path, xml_score([n("D", 4, grace=True) + n("E", 4)])).notes
    assert (notes[0].grace, notes[0].kind, notes[0].duration) == (True, "eighth", 0)
    assert notes[1].kind == "quarter"


@pytest.mark.parametrize("text, expected", [
    ("sharp", "sharp"), ("flat", "flat"), ("natural", "natural"), ("double-sharp", "double-sharp"),
    ("sharp-sharp", "double-sharp"), ("flat-flat", "double-flat"), ("double-flat", "double-flat"),
    ("quarter-flat", None), ("slash-sharp", None),
])
def test_accidentals(tmp_path, text, expected):
    notation = load(tmp_path, xml_score([n("C", 4, accidental=text)]))
    assert notation.notes[0].accidental == expected
    assert notation.has_printed_accidentals is True


def test_no_printed_accidentals(tmp_path):
    assert load(tmp_path, xml_score([n("C", 4, alter=1)])).has_printed_accidentals is False


def test_rests(tmp_path):
    body = r(1, type_="quarter") + n("C", 4) + r(2, type_="half")
    notation = load(tmp_path, xml_score([body]))
    assert notation.rests == (
        WrittenRest(Fraction(0), Fraction(1), "1", Fraction(1), "quarter", 0, "1", 1, False, 0),
        WrittenRest(Fraction(2), Fraction(2), "1", Fraction(3), "half", 0, "1", 1, False, 0),
    )


def test_rest_kind_derived_and_dotted(tmp_path):
    notation = load(tmp_path, xml_score([r(3) + n("C", 4)], "<divisions>2</divisions>"))
    assert (notation.rests[0].kind, notation.rests[0].dots) == ("quarter", 1)


def test_whole_measure_rests(tmp_path):
    attrs = "<divisions>1</divisions><time><beats>3</beats><beat-type>4</beat-type></time>"
    measures = [n("C", 4, 3, type_="half", dots=1),
                r(3, measure=True),                  # measure="yes"
                r(3, type_="half", dots=1),          # as long as the bar, alone in its voice
                r(2) + n("C", 4)]                    # shorter: an ordinary rest
    rests = load(tmp_path, xml_score(measures, attrs)).rests
    assert [(x.measure, x.whole_measure, x.kind, x.dots) for x in rests] == [
        ("2", True, "whole", 0), ("3", True, "whole", 0), ("4", False, "half", 0)]


def test_whole_measure_rest_is_judged_per_voice(tmp_path):
    # Voice 2 rests the whole bar alone in its voice while voice 1 has notes: a bar rest.
    # Two half rests in one voice are two ordinary rests.
    body = n("C", 5, 2) + n("D", 5, 2) + BACKUP.format(4) + r(4, voice=2, type_="whole")
    rests = load(tmp_path, xml_score([body])).rests
    assert [(x.voice, x.whole_measure) for x in rests] == [("2", True)]
    body = r(2) + r(2)
    rests = load(tmp_path, xml_score([body])).rests
    assert [x.whole_measure for x in rests] == [False, False]


def test_hidden_rests_are_left_out(tmp_path):
    body = n("C", 4, 2) + '<note print-object="no"><rest/><duration>2</duration><voice>1</voice></note>'
    assert load(tmp_path, xml_score([body])).rests == ()


def test_measures_with_key_time_and_clef(tmp_path):
    attrs = ("<divisions>1</divisions><key><fifths>-2</fifths></key>"
             "<time><beats>3</beats><beat-type>4</beat-type></time>"
             "<clef><sign>F</sign><line>4</line></clef>")
    change = ("<attributes><key><fifths>3</fifths></key>"
              "<time><beats>6</beats><beat-type>8</beat-type></time>"
              "<clef><sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change></clef>"
              "</attributes>")
    measures = [n("C", 3, 3), n("C", 3, 3), change + n("C", 3, 3)]
    assert load(tmp_path, xml_score(measures, attrs)).measures == (
        WrittenMeasure("1", Fraction(0), Fraction(3), -2, (3, 4), ("F", 4, 0)),
        WrittenMeasure("2", Fraction(3), Fraction(3), None, None, None),
        WrittenMeasure("3", Fraction(6), Fraction(3), 3, (6, 8), ("G", 2, -1)),
    )


def test_signatures_of_other_staves_are_ignored(tmp_path):
    attrs = ("<divisions>1</divisions><staves>2</staves>"
             '<key number="2"><fifths>4</fifths></key>'
             '<clef number="2"><sign>F</sign><line>4</line></clef>'
             '<clef number="1"><sign>G</sign><line>2</line></clef>')
    m = load(tmp_path, xml_score([n("C", 4)], attrs)).measures[0]
    assert (m.key, m.clef) == (None, ("G", 2, 0))


def test_clef_without_line_uses_the_usual_line(tmp_path):
    attrs = "<divisions>1</divisions><clef><sign>F</sign></clef>"
    assert load(tmp_path, xml_score([n("C", 3)], attrs)).measures[0].clef == ("F", 4, 0)


@pytest.mark.parametrize("time", [
    "<time><beats>3+2</beats><beat-type>8</beat-type></time>",
    "<time><beats>x</beats><beat-type>4</beat-type></time>",
    "<time><senza-misura/></time>",
])
def test_unusable_time_is_none(tmp_path, time):
    m = load(tmp_path, xml_score([n("C", 4)], f"<divisions>1</divisions>{time}")).measures[0]
    assert m.time is None


def test_measure_length_is_the_furthest_cursor(tmp_path):
    body = n("C", 4, 2) + BACKUP.format(2) + n("E", 3, 3, voice=2)
    assert load(tmp_path, xml_score([body, n("C", 4)])).measures[1].onset == 3
    assert load(tmp_path, xml_score([body])).measures[0].length == 3


def test_ties_are_marked_on_each_element(tmp_path):
    notes = load(tmp_path, xml_score([n("C", 4, 4, tie="start"),
                                      n("C", 4, 2, tie="both") + n("C", 4, 2, tie="stop")])).notes
    assert [(w.tie_start, w.tie_stop) for w in notes] == [(True, False), (True, True), (False, True)]
    assert [w.note_id for w in notes] == [0, 0, 0]


def test_ids_agree_with_read_score(tmp_path):
    # Chords, two voices, a rest, grace notes and a tie across a barline.
    m1 = (n("C", 4) + n("E", 4, chord=True) + n("G", 4, chord=True) + r(1)
          + n("D", 5, grace=True) + n("E", 5, 2, tie="start")
          + BACKUP.format(4) + n("C", 3, 4, voice=2, tie="start"))
    m2 = (n("E", 5, 2, tie="stop") + n("F", 5, grace=True) + n("G", 5, chord=True, grace=True)
          + n("A", 5, 2) + BACKUP.format(4) + n("C", 3, 2, voice=2, tie="stop") + r(2, voice=2))
    ids, score = chain_ids(tmp_path, xml_score([m1, m2]))
    assert ids == [0, 1, 2, 3, 4, 5, 4, 7, 8, 9, 5]
    assert sorted({i for i in ids}) == sorted(note.id for note in score.notes)
    # Each written note that starts a chain sits at its Note's onset.
    starts = {i: w for i, w in enumerate(read_notation(tmp_path / "ids.musicxml").notes) if w.note_id == i}
    assert {i: w.onset for i, w in starts.items()} == {note.id: note.onset for note in score.notes}


def test_study_fixture():
    notation = read_notation(STUDY)
    assert len(notation.notes) == 16
    grace = [w for w in notation.notes if w.grace]
    assert [(w.step, w.octave, w.measure, w.kind) for w in grace] == [("D", 5, "3", "eighth")]
    tied = [(w.measure, w.tie_start, w.tie_stop, w.note_id) for w in notation.notes
            if w.tie_start or w.tie_stop]
    assert tied == [("2", True, False, 10), ("3", False, True, 10)]
    assert [(x.measure, x.onset, x.kind, x.whole_measure) for x in notation.rests] == [
        ("3", 10, "half", False), ("4", 12, "half", False)]
    assert [m.number for m in notation.measures] == ["1", "2", "3", "4"]
    assert (notation.measures[0].key, notation.measures[0].time, notation.measures[0].clef) == (
        0, (4, 4), ("G", 2, 0))
    assert notation.has_printed_accidentals is False
    assert [(w.kind, w.voice) for w in notation.notes[:5]] == [("quarter", "1")] * 4 + [("whole", "2")]


def test_same_errors_as_read_score(tmp_path):
    for text in ("hello", "<score-timewise/>"):
        with pytest.raises(ValueError):
            load(tmp_path, text)
    with pytest.raises(ValueError, match="out of range"):
        load(tmp_path, xml_score([n("C", 4)]), part=2)


def test_second_part(tmp_path):
    from helpers import TWO_PART_SCORE

    notation = load(tmp_path, TWO_PART_SCORE.format(p1=n("E", 5), p2=n("E", 3)), part=1)
    assert [(w.step, w.octave) for w in notation.notes] == [("E", 3)]


def test_measure_index_is_the_bar_the_element_was_read_in(tmp_path):
    # The grace note ends bar 1: its onset is bar 2's start, but it belongs to bar 1.
    notation = load(tmp_path, xml_score([n("C", 4, 4) + n("B", 4, grace=True), r(2) + n("D", 4, 2)]))
    assert [(w.step, w.onset, w.measure_index) for w in notation.notes] == [
        ("C", 0, 0), ("B", 4, 0), ("D", 6, 1)]
    assert [x.measure_index for x in notation.rests] == [1]
