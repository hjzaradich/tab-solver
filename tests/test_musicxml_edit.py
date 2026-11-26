"""``tabsolver.musicxml_edit``: corrections on the file (written symbols changed, pitches re-derived)."""

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from helpers import mxl_bytes, xml_note as n, xml_rest as r, xml_score

from tabsolver.musicxml import read_notation, read_score
from tabsolver.musicxml_edit import (EditResult, add_note, delete_note, move_note, set_accidental,
                                     set_clef, set_key)

STUDY = Path(__file__).parent / "fixtures" / "study.musicxml"
BACKUP = "<backup><duration>{}</duration></backup>"
TREBLE = "<divisions>1</divisions><clef><sign>G</sign><line>2</line></clef>"


# --- helpers ---

def write(tmp_path, text, name="src.musicxml") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def run(tmp_path, text, edit, *, changed=(), merged=False, **kw):
    """Apply ``edit`` to ``text``; check the id map against read_score, that both readers work,
    and that only the notes in ``changed`` (old ids) changed their sounding pitch."""
    src = write(tmp_path, text)
    dst = tmp_path / "dst.musicxml"
    result = edit(src, dst, **kw)
    assert isinstance(result, EditResult)
    check_ids(src, dst, result, merged=merged)
    check_pitches(src, dst, result, changed)
    read_notation(dst)
    return result, dst


def check_pitches(src, dst, result, changed):
    """A correction never changes the pitch of a note it was not meant to change: every
    mapped note keeps its sounding pitch unless its old id is in ``changed``, and every
    note in ``changed`` did change."""
    old, new = read_score(src, octave_shift=0), read_score(dst, octave_shift=0)
    for o, m in result.id_map.items():
        if m is None:
            continue
        before, after = old.by_id(o).pitch, new.by_id(m).pitch
        if o in changed:
            assert before != after, f"note {o} should have changed"
        else:
            assert before == after, f"note {o} changed from {before} to {after}"


def check_ids(src, dst, result, merged=False):
    """The id map is exact: every old note maps to the new note at the same time, or to None;
    the mapped ids and the created note are exactly the new file's notes."""
    old, new = read_score(src), read_score(dst)
    assert set(result.id_map) == {x.id for x in old.notes}
    mapped = {o: m for o, m in result.id_map.items() if m is not None}
    if merged:  # two tie chains joined: two old notes are one new note (checked by the caller)
        mapped = {o: m for o, m in mapped.items() if min(k for k, v in mapped.items() if v == m) == o}
    assert len(set(mapped.values())) == len(mapped)
    created = {result.new_id} if result.new_id is not None else set()
    assert set(mapped.values()) | created == {x.id for x in new.notes}
    assert not (set(mapped.values()) & created)
    for o, m in mapped.items():
        a, b = old.by_id(o), new.by_id(m)
        if merged:  # a joined chain lasts longer than its first note did
            assert (a.onset, a.grace, a.measure) == (b.onset, b.grace, b.measure)
        else:
            assert (a.onset, a.duration, a.grace, a.measure) == (b.onset, b.duration, b.grace, b.measure)


def pitches(path):
    """(id, written MIDI pitch) of every note, as read_score gives them (no octave shift)."""
    return [(x.id, x.pitch) for x in read_score(path, octave_shift=0).notes]


def midi(name):
    from tabsolver.pitch import parse_pitch
    return parse_pitch(name)


def part(path):
    return ET.parse(path).getroot().find("part")


def note_els(path):
    return part(path).findall(".//note")


def spelled(path):
    """(step, alter, octave, accidental) of every pitched <note> in document order."""
    out = []
    for el in note_els(path):
        p = el.find("pitch")
        if p is None:
            continue
        alter = p.find("alter")
        acc = el.find("accidental")
        out.append((p.findtext("step"), int(alter.text) if alter is not None else 0,
                    int(p.findtext("octave")), acc.text if acc is not None else None))
    return out


def without_notes(path) -> bytes:
    """The whole file with every <note> taken out: what an edit of notes must leave alone."""
    root = ET.parse(path).getroot()
    for m in root.iter("measure"):
        for el in m.findall("note"):
            m.remove(el)
    return ET.tostring(root)


def xml_of(el) -> bytes:
    return ET.tostring(el)


def identity(result, count):
    assert result.id_map == {i: i for i in range(count)} and result.new_id is None


# --- set_key ---

SCANNED_A_MAJOR = xml_score([
    n("F", 4) + n("C", 5) + n("G", 4) + n("D", 5),
    n("C", 5, accidental="natural") + n("C", 5) + n("A", 4) + n("E", 5),
    n("G", 4, 4),
], TREBLE + "<time><beats>4</beats><beat-type>4</beat-type></time>")


def test_scanner_case_set_key_three_sharps(tmp_path):
    result, dst = run(tmp_path, SCANNED_A_MAJOR, set_key, fifths=3, changed={0, 1, 2, 8})
    identity(result, 9)
    assert [p for _, p in pitches(dst)] == [midi(x) for x in
                                            ("F#4", "C#5", "G#4", "D5", "C5", "C5", "A4", "E5", "G#4")]
    # The printed natural stays (and stays in force for the bar); nothing else needs a sign.
    assert [s[3] for s in spelled(dst)] == [None, None, None, None, "natural", None, None, None, None]
    attrs = part(dst).find("measure/attributes")
    assert [c.tag for c in attrs] == ["divisions", "key", "clef", "time"]
    assert attrs.find("key/fifths").text == "3"
    assert len(part(dst).findall(".//key")) == 1


def test_set_key_without_printed_accidentals(tmp_path):
    result, dst = run(tmp_path, xml_score([n("F", 4) + n("C", 5) + n("B", 4)], TREBLE), set_key, fifths=-1,
                      changed={2})
    assert [p for _, p in pitches(dst)] == [midi("F4"), midi("C5"), midi("A#4")]
    assert spelled(dst) == [("F", 0, 4, None), ("C", 0, 5, None), ("B", -1, 4, None)]


def test_set_key_reads_signs_under_the_old_key(tmp_path):
    # In G major an F# prints no sign and an F natural prints a natural. In C major, the
    # unsigned F is F natural and the natural stays natural (now written out).
    text = xml_score([n("F", 4, alter=1) + n("F", 4, 1) + n("F", 4, alter=1)],
                     TREBLE + "<key><fifths>1</fifths></key>")
    result, dst = run(tmp_path, text, set_key, fifths=0, changed={0})
    # The file printed no signs and needs none written: the derived ones still say it.
    assert spelled(dst) == [("F", 0, 4, None), ("F", 0, 4, None), ("F", 1, 4, None)]
    assert [p for _, p in pitches(dst)] == [midi("F4"), midi("F4"), midi("F#4")]


def test_set_key_removes_every_other_key(tmp_path):
    change = '<attributes><key><fifths>-2</fifths></key></attributes>'
    other_staff = '<attributes><key number="2"><fifths>1</fifths></key><time><beats>4</beats>' \
                  '<beat-type>4</beat-type></time></attributes>'
    text = xml_score([n("B", 4, 4), change + n("B", 4, 4, alter=-1), other_staff + n("E", 5, 4, alter=-1)],
                     TREBLE + "<key><fifths>0</fifths></key>")
    result, dst = run(tmp_path, text, set_key, fifths=2, changed={1, 2})
    keys = part(dst).findall(".//key")
    assert len(keys) == 1 and keys[0].findtext("fifths") == "2"
    measures = part(dst).findall("measure")
    # The attributes that held only the key change are gone; the other keeps its time signature.
    assert measures[1].find("attributes") is None
    assert [c.tag for c in measures[2].find("attributes")] == ["time"]
    # Signs are read under the old keys: no note printed one (the flats came from the key
    # change), so in two sharps all three are plain.
    assert spelled(dst) == [("B", 0, 4, None), ("B", 0, 4, None), ("E", 0, 5, None)]


def test_set_key_creates_attributes_when_missing(tmp_path):
    text = ('<?xml version="1.0" encoding="UTF-8"?><score-partwise><part-list><score-part id="P1">'
            '<part-name>x</part-name></score-part></part-list><part id="P1"><measure number="1">'
            '<print/>' + n("F", 4) + "</measure></part></score-partwise>")
    result, dst = run(tmp_path, text, set_key, fifths=1, changed={0})
    m = part(dst).find("measure")
    assert [c.tag for c in m] == ["print", "attributes", "note"]
    assert m.findtext("attributes/key/fifths") == "1"
    assert pitches(dst) == [(0, midi("F#4"))]


@pytest.mark.parametrize("fifths", [8, -8, True, 1.0, "3", None])
def test_set_key_refuses_bad_values(tmp_path, fifths):
    src = write(tmp_path, xml_score([n("C", 4)]))
    with pytest.raises(ValueError, match="key signature"):
        set_key(src, tmp_path / "d.musicxml", fifths=fifths)
    assert not (tmp_path / "d.musicxml").exists()


# --- set_clef ---

def test_set_clef_treble_to_bass_keeps_positions(tmp_path):
    # E4 on the bottom line becomes G2; in one sharp, F5 on the top line was F#, and A3
    # (the bass top line) is not in the key.
    text = xml_score([n("E", 4) + n("F", 5, alter=1) + n("C", 5) + n("B", 4)],
                     "<divisions>1</divisions><key><fifths>1</fifths></key>"
                     "<clef><sign>G</sign><line>2</line></clef>")
    result, dst = run(tmp_path, text, set_clef, sign="F", line=4, changed={0, 1, 2, 3})
    identity(result, 4)
    assert spelled(dst) == [("G", 0, 2, None), ("A", 0, 3, None), ("E", 0, 3, None), ("D", 0, 3, None)]
    clefs = part(dst).findall(".//clef")
    assert len(clefs) == 1 and (clefs[0].findtext("sign"), clefs[0].findtext("line")) == ("F", "4")
    assert clefs[0].find("clef-octave-change") is None


def test_set_clef_treble_to_treble8_drops_an_octave(tmp_path):
    text = xml_score([n("E", 4) + n("B", 5)], TREBLE)
    result, dst = run(tmp_path, text, set_clef, sign="G", line=2, octave_change=-1, changed={0, 1})
    assert spelled(dst) == [("E", 0, 3, None), ("B", 0, 4, None)]
    clef = part(dst).find(".//clef")
    assert clef.findtext("clef-octave-change") == "-1"
    assert read_notation(dst).measures[0].clef == ("G", 2, -1)


def test_set_clef_without_a_clef_assumes_treble_and_removes_later_clefs(tmp_path):
    later = "<attributes><clef><sign>F</sign><line>4</line></clef></attributes>"
    text = xml_score([n("E", 4, 4), later + n("G", 2, 4)], "<divisions>1</divisions>")
    result, dst = run(tmp_path, text, set_clef, sign="G", line=2, octave_change=-1, changed={0, 1})
    # Bar 1 was under the assumed treble clef, bar 2 under the bass clef: each keeps its position.
    assert spelled(dst) == [("E", 0, 3, None), ("E", 0, 3, None)]
    assert len(part(dst).findall(".//clef")) == 1
    assert part(dst).findall("measure")[1].find("attributes") is None


def test_set_clef_leaves_other_staves_alone(tmp_path):
    attrs = ('<divisions>1</divisions><staves>2</staves>'
             '<clef number="1"><sign>G</sign><line>2</line></clef>'
             '<clef number="2"><sign>F</sign><line>4</line></clef>')
    text = xml_score([n("E", 4, staff=1) + BACKUP.format(1) + n("G", 2, staff=2, voice=2)], attrs)
    result, dst = run(tmp_path, text, set_clef, sign="F", line=4, changed={0})
    assert spelled(dst) == [("G", 0, 2, None), ("G", 0, 2, None)]
    clefs = part(dst).find("measure/attributes").findall("clef")
    assert [(c.get("number"), c.findtext("sign")) for c in clefs] == [("1", "F"), ("2", "F")]


def test_set_clef_to_the_same_clef_changes_nothing(tmp_path):
    src = write(tmp_path, xml_score([n("E", 4, accidental="sharp", alter=1) + n("C", 5)], TREBLE))
    result = set_clef(src, tmp_path / "d.musicxml", sign="G", line=2)
    identity(result, 2)
    assert result.changed is False and not (tmp_path / "d.musicxml").exists()


@pytest.mark.parametrize("kw", [dict(sign="X", line=2), dict(sign="G", line=6), dict(sign="G", line=True),
                                dict(sign="G", line=2, octave_change=3), dict(sign="TAB", line=5)])
def test_set_clef_refuses_bad_values(tmp_path, kw):
    src = write(tmp_path, xml_score([n("C", 4)]))
    with pytest.raises(ValueError, match="clef"):
        set_clef(src, tmp_path / "d.musicxml", **kw)


# --- move_note ---

def test_move_note_moves_its_whole_tie_chain_across_the_bar_line(tmp_path):
    text = xml_score([n("C", 5, 4, tie="start"), n("C", 5, 2, tie="stop") + n("D", 5, 2)], TREBLE)
    result, dst = run(tmp_path, text, move_note, note_id=0, steps=1, changed={0})
    assert result.id_map == {0: 0, 2: 2}
    assert [s[:3] for s in spelled(dst)] == [("D", 0, 5), ("D", 0, 5), ("D", 0, 5)]
    assert read_score(dst).notes[0].duration == 6  # still one tied note
    assert [len(e.findall("tie")) for e in note_els(dst)] == [1, 1, 0]


def test_move_note_drops_its_sign_and_later_notes_follow(tmp_path):
    # F#4 (printed) then an unsigned F4 that is sharp because of it. Moving the first one up
    # leaves the second as printed: a plain F.
    text = xml_score([n("F", 4, alter=1, accidental="sharp") + n("F", 4, alter=1) + n("A", 4)], TREBLE)
    result, dst = run(tmp_path, text, move_note, note_id=0, steps=1, changed={0, 1})
    assert spelled(dst) == [("G", 0, 4, None), ("F", 0, 4, None), ("A", 0, 4, None)]


def test_move_note_takes_the_key_of_its_new_line(tmp_path):
    text = xml_score([n("E", 4) + n("E", 5)], TREBLE + "<key><fifths>2</fifths></key>")
    result, dst = run(tmp_path, text, move_note, note_id=1, steps=-2, changed={1})
    assert spelled(dst)[1] == ("C", 1, 5, None)
    result, dst = run(tmp_path, text, move_note, note_id=0, steps=7, changed={0})
    assert spelled(dst)[0] == ("E", 0, 5, None)


def test_move_note_in_a_chord_moves_only_that_note(tmp_path):
    text = xml_score([n("C", 4) + n("E", 4, chord=True) + n("G", 4, chord=True)], TREBLE)
    result, dst = run(tmp_path, text, move_note, note_id=1, steps=-1, changed={1})
    assert [s[:3] for s in spelled(dst)] == [("C", 0, 4), ("D", 0, 4), ("G", 0, 4)]


@pytest.mark.parametrize("steps", [0, 15, -15, True, 1.0, "1"])
def test_move_note_refuses_bad_steps(tmp_path, steps):
    src = write(tmp_path, xml_score([n("C", 4)]))
    with pytest.raises(ValueError):
        move_note(src, tmp_path / "d.musicxml", note_id=0, steps=steps)


def test_move_note_refuses_leaving_the_written_range(tmp_path):
    src = write(tmp_path, xml_score([n("C", 0)]))
    with pytest.raises(ValueError, match="lower"):
        move_note(src, tmp_path / "d.musicxml", note_id=0, steps=-1)


# --- set_accidental ---

def test_set_accidental_affects_later_notes_in_the_bar(tmp_path):
    text = xml_score([n("F", 4) + n("F", 4) + n("F", 5) + n("F", 4), n("F", 4)], TREBLE)
    result, dst = run(tmp_path, text, set_accidental, note_id=1, accidental="sharp", changed={1, 3})
    identity(result, 5)
    assert spelled(dst) == [("F", 0, 4, None), ("F", 1, 4, "sharp"), ("F", 0, 5, None),
                            ("F", 1, 4, None), ("F", 0, 4, None)]
    back, dst2 = run(tmp_path, dst.read_text(encoding="utf-8"), set_accidental, note_id=1, accidental=None,
                      changed={1, 3})
    assert spelled(dst2) == [("F", 0, 4, None)] * 2 + [("F", 0, 5, None)] + [("F", 0, 4, None)] * 2


def test_set_accidental_natural_in_a_key(tmp_path):
    text = xml_score([n("F", 4, alter=1) + n("F", 4, alter=1)], TREBLE + "<key><fifths>1</fifths></key>")
    result, dst = run(tmp_path, text, set_accidental, note_id=0, accidental="natural", changed={0, 1})
    assert spelled(dst) == [("F", 0, 4, "natural"), ("F", 0, 4, None)]
    result, dst = run(tmp_path, text, set_accidental, note_id=1, accidental="flat", changed={1})
    assert spelled(dst) == [("F", 1, 4, None), ("F", -1, 4, "flat")]


def test_set_accidental_on_a_tied_note_sets_the_first_element(tmp_path):
    text = xml_score([n("C", 5, 4, tie="start"), n("C", 5, 2, tie="stop") + n("C", 5, 2)], TREBLE)
    result, dst = run(tmp_path, text, set_accidental, note_id=0, accidental="sharp", changed={0, 2})
    # The continuation follows its note; it keeps C# in force for the rest of bar 2.
    assert spelled(dst) == [("C", 1, 5, "sharp"), ("C", 1, 5, None), ("C", 1, 5, None)]


def test_set_accidental_leaves_everything_else_alone(tmp_path):
    text = xml_score([n("E", 4, alter=-1, accidental="flat", stem="up") + n("G", 4, type_="quarter"),
                      r(2) + n("B", 4, 2, alter=-1, accidental="flat")],
                     TREBLE + "<time><beats>2</beats><beat-type>4</beat-type></time>")
    src = write(tmp_path, text, "orig.musicxml")
    result, dst = run(tmp_path, text, set_accidental, note_id=1, accidental="sharp", changed={1})
    before, after = note_els(src), note_els(dst)
    assert without_notes(src) == without_notes(dst)
    assert [xml_of(e) for i, e in enumerate(after) if i != 1] == [xml_of(e) for i, e in enumerate(before) if i != 1]
    assert spelled(dst)[1] == ("G", 1, 4, "sharp")


@pytest.mark.parametrize("accidental", ["double-sharp", "sharp-sharp", "", 1, True])
def test_set_accidental_refuses_others(tmp_path, accidental):
    src = write(tmp_path, xml_score([n("C", 4)]))
    with pytest.raises(ValueError, match="accidental"):
        set_accidental(src, tmp_path / "d.musicxml", note_id=0, accidental=accidental)


# --- the file states its symbols ---

def test_an_edit_writes_only_the_notes_it_changes(tmp_path):
    # Untouched notes keep their elements as they were, even an <alter>0</alter>.
    text = xml_score([n("F", 4, alter=1) + n("F", 4, alter=1) + n("C", 4, alter=0) + n("A", 4)], TREBLE)
    text = text.replace("<step>C</step><octave>", "<step>C</step><alter>0</alter><octave>")
    src = write(tmp_path, text, "orig.musicxml")
    result, dst = run(tmp_path, text, move_note, note_id=3, steps=1, changed={3})
    assert [xml_of(e) for e in note_els(dst)[:3]] == [xml_of(e) for e in note_els(src)[:3]]
    assert spelled(dst)[3] == ("B", 0, 4, None)


def test_a_file_without_signs_gets_all_its_signs_when_one_is_written(tmp_path):
    # Writing one <accidental> makes the file "print its accidentals" (N11), so the signs the
    # other notes had by derivation are written too; no <alter> of theirs is touched.
    text = xml_score([n("F", 4, alter=1) + n("F", 4, alter=1) + n("C", 4, alter=0) + n("A", 4)], TREBLE)
    result, dst = run(tmp_path, text, set_accidental, note_id=3, accidental="sharp", changed={3})
    assert spelled(dst) == [("F", 1, 4, "sharp"), ("F", 1, 4, None), ("C", 0, 4, None), ("A", 1, 4, "sharp")]
    # The sign sits where MusicXML wants it: after type/dots, before stem/staff/notations.
    assert [c.tag for c in note_els(dst)[0]] == ["pitch", "duration", "voice", "accidental"]


# --- delete_note ---

def test_delete_a_lone_note_leaves_a_rest_of_the_same_length(tmp_path):
    lone = n("D", 5, 1, type_="quarter", stem="down", accidental="natural").replace(
        "</note>", "<beam number=\"1\">begin</beam><notations><fermata/></notations></note>")
    text = xml_score([n("C", 5) + lone + n("E", 5, 2)], TREBLE)
    result, dst = run(tmp_path, text, delete_note, note_id=1)
    assert result.id_map == {0: 0, 1: None, 2: 1} and result.new_id is None
    rest = note_els(dst)[1]
    assert [c.tag for c in rest] == ["rest", "duration", "voice", "type"]
    assert [(x.onset, x.pitch) for x in read_score(dst, octave_shift=0).notes] == [(0, midi("C5")), (2, midi("E5"))]
    assert [(w.onset, w.kind) for w in read_notation(dst).rests] == [(1, "quarter")]


def test_delete_a_chord_member(tmp_path):
    text = xml_score([n("C", 4) + n("E", 4, chord=True) + n("G", 4, chord=True) + n("A", 4)], TREBLE)
    result, dst = run(tmp_path, text, delete_note, note_id=1)
    assert result.id_map == {0: 0, 1: None, 2: 1, 3: 2}
    assert [s[0] for s in spelled(dst)] == ["C", "G", "A"]


def test_delete_a_chord_head_hands_the_chord_to_the_next_member(tmp_path):
    text = xml_score([n("C", 4) + n("E", 4, chord=True) + n("G", 4, chord=True) + n("A", 4)], TREBLE)
    result, dst = run(tmp_path, text, delete_note, note_id=0)
    assert result.id_map == {0: None, 1: 0, 2: 1, 3: 2}
    els = note_els(dst)
    assert [e.find("chord") is not None for e in els] == [False, True, False]
    assert [(x.onset, x.duration) for x in read_score(dst).notes] == [(0, 1), (0, 1), (1, 1)]


def test_delete_a_chord_head_whose_member_is_shorter_keeps_the_time(tmp_path):
    # The member that becomes the chord's first note takes the removed note's length, since
    # that length is what moves time on; the note after it stays where it was.
    src = write(tmp_path, xml_score([n("C", 4, 2) + n("E", 4, 1, chord=True) + n("A", 4, 2)], TREBLE))
    result = delete_note(src, tmp_path / "dst.musicxml", note_id=0)
    assert result.id_map == {0: None, 1: 0, 2: 1}
    assert [(x.onset, x.duration) for x in read_score(tmp_path / "dst.musicxml").notes] == [(0, 2), (2, 2)]


def test_a_move_that_needs_no_sign_leaves_other_notes_alone(tmp_path):
    body = n("F", 4, alter=1) + n("B", 4, alter=-1) + n("C", 5) + n("B", 4, alter=-1)
    src = write(tmp_path, xml_score([body, n("F", 4, alter=1) + n("E", 4, 3)], TREBLE), "orig.musicxml")
    result, dst = run(tmp_path, src.read_text(encoding="utf-8"), move_note, note_id=2, steps=1, changed={2})
    before, after = note_els(src), note_els(dst)
    for i, (a, b) in enumerate(zip(before, after)):
        if i != 2:
            assert xml_of(a) == xml_of(b), i
    assert [s[3] for s in spelled(dst)] == [None] * 6
    assert without_notes(src) == without_notes(dst)


def test_delete_a_grace_note_removes_it(tmp_path):
    text = xml_score([n("C", 5, 2) + n("D", 5, grace=True) + n("E", 5, 2)], TREBLE)
    result, dst = run(tmp_path, text, delete_note, note_id=1)
    assert result.id_map == {0: 0, 1: None, 2: 1}
    assert len(note_els(dst)) == 2 and read_notation(dst).rests == ()


def test_delete_a_tied_note_turns_each_element_into_a_rest(tmp_path):
    text = xml_score([n("C", 4, 2) + n("C", 5, 2, tie="start", type_="half"),
                      n("C", 5, 2, tie="stop", type_="half") + n("D", 5, 2)], TREBLE)
    result, dst = run(tmp_path, text, delete_note, note_id=1)
    assert result.id_map == {0: 0, 1: None, 3: 1}
    assert [(w.onset, w.duration) for w in read_notation(dst).rests] == [(2, 2), (4, 2)]
    assert [x.onset for x in read_score(dst).notes] == [0, 6]
    assert not list(part(dst).iter("tie"))


def test_delete_cleans_up_ties_that_pointed_at_the_removed_note(tmp_path):
    # Two notes tie into the same C5; the first claims it. Deleting that chain leaves the
    # second one's tie pointing at nothing, so it goes.
    body = (n("C", 5, 2, tie="start") + n("C", 5, 2, tie="stop") + BACKUP.format(4)
            + n("C", 5, 2, tie="start", voice=2) + r(2, voice=2))
    result, dst = run(tmp_path, xml_score([body], TREBLE), delete_note, note_id=0)
    assert result.id_map == {0: None, 2: 0}
    assert not list(part(dst).iter("tie"))


def test_delete_in_the_study_fixture(tmp_path):
    text = STUDY.read_text(encoding="utf-8")
    assert len(read_score(STUDY).notes) == 15
    result, dst = run(tmp_path, text, delete_note, note_id=12)  # the grace note
    assert len(read_score(dst).notes) == 14
    assert result.id_map[12] is None and result.id_map[13] == 12 and result.id_map[10] == 10


@pytest.mark.parametrize("note_id", [99, -1, 11, True, "0"])
def test_unknown_notes_are_refused(tmp_path, note_id):
    # 11 is the second element of a tie chain, not a note of its own.
    src = write(tmp_path, STUDY.read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="That note is not in this piece."):
        delete_note(src, tmp_path / "d.musicxml", note_id=note_id)


# --- add_note ---

def test_add_note_makes_a_chord_member(tmp_path):
    first = n("C", 4, 2, type_="half", dots=0, stem="up", staff=1, voice=2, tie="start")
    text = xml_score([first + n("D", 4, 2)], TREBLE)
    result, dst = run(tmp_path, text, add_note, note_id=0, steps=2)
    assert result.new_id == 1 and result.id_map == {0: 0, 1: 2}
    new = note_els(dst)[1]
    assert [c.tag for c in new] == ["chord", "pitch", "duration", "voice", "type", "stem", "staff"]
    assert (new.findtext("duration"), new.findtext("voice"), new.findtext("type"), new.findtext("stem"),
            new.findtext("staff")) == ("2", "2", "half", "up", "1")
    assert spelled(dst)[1] == ("E", 0, 4, None)
    assert read_score(dst).by_id(1).onset == 0


def test_add_note_below_takes_the_key(tmp_path):
    text = xml_score([n("E", 5) + n("A", 4)], TREBLE + "<key><fifths>3</fifths></key>")
    result, dst = run(tmp_path, text, add_note, note_id=1, steps=2)
    assert result.new_id == 2 and spelled(dst)[2] == ("C", 1, 5, None)
    result, dst = run(tmp_path, text, add_note, note_id=0, steps=-2)
    assert result.new_id == 1 and result.id_map == {0: 0, 1: 2}
    assert spelled(dst)[1] == ("C", 1, 5, None)


def test_add_note_after_a_chord_member(tmp_path):
    text = xml_score([n("C", 4) + n("G", 4, chord=True) + n("A", 4)], TREBLE)
    result, dst = run(tmp_path, text, add_note, note_id=1, steps=2)
    assert result.new_id == 2 and result.id_map == {0: 0, 1: 1, 2: 3}
    assert [s[0] for s in spelled(dst)] == ["C", "G", "B", "A"]


def test_add_note_refusals(tmp_path):
    src = write(tmp_path, xml_score([n("D", 5, grace=True) + n("C", 4) + n("E", 4, chord=True)], TREBLE))
    with pytest.raises(ValueError, match="^A note cannot be added to a grace note.$"):
        add_note(src, tmp_path / "d.musicxml", note_id=0, steps=2)
    with pytest.raises(ValueError, match="^That chord already has this note.$"):
        add_note(src, tmp_path / "d.musicxml", note_id=1, steps=2)
    with pytest.raises(ValueError, match="^That chord already has this note.$"):
        add_note(src, tmp_path / "d.musicxml", note_id=2, steps=-2)
    assert not (tmp_path / "d.musicxml").exists()


# --- files ---

def test_dst_may_be_src_and_mxl_is_read(tmp_path):
    src = write(tmp_path, xml_score([n("C", 4)], TREBLE))
    move_note(src, src, note_id=0, steps=1)
    assert spelled(src) == [("D", 0, 4, None)]
    assert src.read_bytes().startswith(b"<?xml version='1.0' encoding='UTF-8'?>")
    mxl = tmp_path / "s.mxl"
    mxl.write_bytes(mxl_bytes(xml_score([n("C", 4)], TREBLE)))
    move_note(mxl, tmp_path / "out.musicxml", note_id=0, steps=-1)
    assert spelled(tmp_path / "out.musicxml") == [("B", 0, 3, None)]


def test_second_part(tmp_path):
    from helpers import TWO_PART_SCORE
    src = write(tmp_path, TWO_PART_SCORE.format(p1=n("E", 5), p2=n("E", 3)))
    result = move_note(src, tmp_path / "d.musicxml", part=1, note_id=0, steps=1)
    assert result.id_map == {0: 0}
    assert read_score(tmp_path / "d.musicxml", part=0, octave_shift=0).notes[0].pitch == midi("E5")
    assert read_score(tmp_path / "d.musicxml", part=1, octave_shift=0).notes[0].pitch == midi("F3")
    with pytest.raises(ValueError, match="out of range"):
        move_note(src, tmp_path / "d.musicxml", part=2, note_id=0, steps=1)


def test_every_edit_on_the_study_keeps_ids_exact(tmp_path):
    text = STUDY.read_text(encoding="utf-8")
    every = set(range(16)) - {11}
    edits = [(set_key, dict(fifths=-3), {0, 2, 6, 9, 13, 14}), (set_clef, dict(sign="F", line=4), every),
             (set_clef, dict(sign="G", line=2, octave_change=-1), every),
             (move_note, dict(note_id=10, steps=-7), {10}), (set_accidental, dict(note_id=6, accidental="flat"), {6}),
             (delete_note, dict(note_id=5), set()), (delete_note, dict(note_id=10), set()),
             (delete_note, dict(note_id=0), set()),
             (add_note, dict(note_id=14, steps=-2), set()), (add_note, dict(note_id=10, steps=2), set())]
    for edit, kw, changed in edits:
        run(tmp_path, text, edit, changed=changed, **kw)  # checks ids and pitches against read_score


# --- a correction never changes the pitch of a note it was not meant to change ---

def test_a_sharp_on_one_staff_does_not_reach_the_other(tmp_path):
    attrs = ("<divisions>1</divisions><staves>2</staves><clef number=\"1\"><sign>G</sign><line>2</line></clef>"
             "<clef number=\"2\"><sign>G</sign><line>2</line></clef>")
    body = (n("C", 4, alter=1, accidental="sharp", staff=1) + n("D", 5, staff=1) + n("E", 5, 2, staff=1)
            + BACKUP.format(4) + n("A", 3, 2, voice=2, staff=2) + n("C", 4, 2, voice=2, staff=2))
    result, dst = run(tmp_path, xml_score([body], attrs), move_note, note_id=1, steps=1, changed={1})
    assert spelled(dst)[4] == ("C", 0, 4, None)
    # Sharpening a plain C4 on staff 1 leaves the C4 on staff 2 as it is.
    plain = xml_score([body.replace("<alter>1</alter>", "").replace("<accidental>sharp</accidental>", "")], attrs)
    result, dst = run(tmp_path, plain, set_accidental, note_id=0, accidental="sharp", changed={0})
    assert spelled(dst)[4][:3] == ("C", 0, 4)


def test_a_note_after_a_tied_sharp_keeps_its_stored_pitch(tmp_path):
    # Engraving where a tie's sharp does not carry on: F#4 tied over the bar line, then a
    # plain F4 (stored as F natural). Moving an unrelated note must not make it F#.
    text = xml_score([n("C", 5, 2) + n("F", 4, 2, alter=1, accidental="sharp", tie="start"),
                      n("F", 4, 1, alter=1, tie="stop") + n("F", 4) + n("A", 4, 2)], TREBLE)
    result, dst = run(tmp_path, text, move_note, note_id=4, steps=1, changed={4})
    assert spelled(dst)[3][:3] == ("F", 0, 4)


def test_inconsistent_scanner_output_is_left_as_it_is(tmp_path):
    # A note stored as C#5 with no sign anywhere near it (a scanner's inconsistency) keeps
    # its pitch when something else in the bar is corrected.
    text = xml_score([n("D", 4, accidental="natural") + n("C", 5, alter=1) + n("G", 4)], TREBLE)
    run(tmp_path, text, move_note, note_id=2, steps=-1, changed={2})
    run(tmp_path, text, set_accidental, note_id=0, accidental="sharp", changed={0})


@pytest.mark.parametrize("first, second", [
    ((move_note, dict(note_id=1, steps=1)), (move_note, dict(note_id=1, steps=-1))),
    ((move_note, dict(note_id=1, steps=7)), (move_note, dict(note_id=1, steps=-7))),
    ((set_accidental, dict(note_id=0, accidental="sharp")), (set_accidental, dict(note_id=0, accidental=None))),
    ((set_key, dict(fifths=3)), (set_key, dict(fifths=0))),
    ((set_clef, dict(sign="F", line=4)), (set_clef, dict(sign="G", line=2))),
    ((add_note, dict(note_id=1, steps=2)), (delete_note, dict(note_id=2))),
])
def test_an_edit_and_its_inverse_give_back_every_pitch(tmp_path, first, second):
    text = xml_score([n("F", 4) + n("C", 5) + n("F", 4) + n("G", 4), n("C", 5, 4)],
                     TREBLE + "<key><fifths>0</fifths></key>")
    src = write(tmp_path, text, "orig.musicxml")
    mid, end = tmp_path / "mid.musicxml", tmp_path / "end.musicxml"
    first[0](src, mid, **first[1])
    second[0](mid, end, **second[1])
    assert pitches(end) == pitches(src)


def test_a_clef_change_in_the_middle_of_a_bar(tmp_path):
    # Bar 2: E4 and G4 under the treble clef, then a bass clef, then G2 and B2. Keeping
    # staff positions under a treble-8 clef gives E3, G3, E3, G3.
    change = "<attributes><clef><sign>F</sign><line>4</line></clef></attributes>"
    text = xml_score([n("C", 5, 4), n("E", 4) + n("G", 4) + change + n("G", 2) + n("B", 2)], TREBLE)
    result, dst = run(tmp_path, text, set_clef, sign="G", line=2, octave_change=-1, changed={0, 1, 2, 3, 4})
    assert [s[:3] for s in spelled(dst)][1:] == [("E", 0, 3), ("G", 0, 3), ("E", 0, 3), ("G", 0, 3)]


def test_a_key_change_in_the_middle_of_a_bar_holds_from_there(tmp_path):
    change = "<attributes><key><fifths>1</fifths></key></attributes>"
    text = xml_score([n("F", 4) + change + n("F", 5, alter=1) + n("A", 4) + n("C", 5)], TREBLE)
    # Moving the A leaves the F before the key change natural and the F after it sharp.
    run(tmp_path, text, move_note, note_id=2, steps=1, changed={2})


def test_the_new_key_goes_at_the_very_start_of_bar_1(tmp_path):
    # Bar 1's only <attributes> comes after its first note.
    text = ('<?xml version="1.0" encoding="UTF-8"?><score-partwise><part-list><score-part id="P1">'
            '<part-name>x</part-name></score-part></part-list><part id="P1"><measure number="1">'
            + n("F", 4) + "<attributes><divisions>1</divisions></attributes>" + n("F", 4)
            + "</measure></part></score-partwise>")
    result, dst = run(tmp_path, text, set_key, fifths=1, changed={0, 1})
    m = part(dst).find("measure")
    assert [c.tag for c in m] == ["attributes", "note", "attributes", "note"]
    assert m[0].findtext("key/fifths") == "1" and m[2].find("key") is None
    result, dst = run(tmp_path, text, set_clef, sign="F", line=4, changed={0, 1})
    assert part(dst).find("measure")[0].findtext("clef/sign") == "F"


# --- edits that change nothing ---

@pytest.mark.parametrize("edit, kw", [
    (set_key, dict(fifths=2)), (set_clef, dict(sign="G", line=2)),
    (set_accidental, dict(note_id=0, accidental="sharp")), (set_accidental, dict(note_id=1, accidental=None)),
])
def test_an_edit_that_changes_nothing_writes_nothing(tmp_path, edit, kw):
    text = xml_score([n("F", 4, alter=1, accidental="sharp") + n("C", 5, alter=1)],
                     TREBLE + "<key><fifths>2</fifths></key>")
    src = write(tmp_path, text)
    result = edit(src, tmp_path / "d.musicxml", **kw)
    assert result.changed is False and result.id_map == {0: 0, 1: 1}
    assert not (tmp_path / "d.musicxml").exists()


def test_set_key_to_no_key_in_a_file_without_one_changes_nothing(tmp_path):
    src = write(tmp_path, xml_score([n("F", 4)], TREBLE))
    assert set_key(src, tmp_path / "d.musicxml", fifths=0).changed is False


def test_set_key_keeps_the_mode_when_the_fifths_stay(tmp_path):
    later = "<attributes><key><fifths>2</fifths></key></attributes>"
    text = xml_score([n("C", 5, 4), later + n("F", 4, 4, alter=1)],
                     TREBLE + "<key><fifths>0</fifths><mode>minor</mode></key>")
    result, dst = run(tmp_path, text, set_key, fifths=0, changed={1})
    keys = part(dst).findall(".//key")
    assert len(keys) == 1 and keys[0].findtext("mode") == "minor"
    result, dst = run(tmp_path, text, set_key, fifths=-1, changed={1})
    assert part(dst).find(".//key").find("mode") is None


# --- delete: what the replacing note and the notes around it keep ---

def test_a_promoted_chord_member_takes_the_type_and_dots(tmp_path):
    head = n("C", 4, 3, type_="half", dots=1)
    member = n("E", 4, 1, chord=True, type_="quarter")
    src = write(tmp_path, xml_score([head + member + n("A", 4)], TREBLE))
    dst = tmp_path / "dst.musicxml"
    result = delete_note(src, dst, note_id=0)
    assert result.id_map == {0: None, 1: 0, 2: 1}
    assert [p for _, p in pitches(dst)] == [midi("E4"), midi("A4")]
    promoted = note_els(dst)[0]
    assert (promoted.findtext("type"), len(promoted.findall("dot")), promoted.findtext("duration")) == ("half", 1, "3")
    assert [c.tag for c in promoted] == ["pitch", "duration", "voice", "type", "dot"]


def slur(kind, number=1):
    return f'<notations><slur type="{kind}" number="{number}"/></notations>'


def test_deleting_a_grace_note_removes_the_other_end_of_its_slur(tmp_path):
    grace = n("D", 5, grace=True).replace("</note>", slur("start") + "</note>")
    main = n("C", 5, 2).replace("</note>", slur("stop") + "</note>")
    other = n("E", 5).replace("</note>", slur("start", 2) + "</note>") + n("F", 5).replace("</note>", slur("stop", 2) + "</note>")
    result, dst = run(tmp_path, xml_score([grace + main + other], TREBLE), delete_note, note_id=0)
    slurs = [(s.get("type"), s.get("number")) for s in part(dst).iter("slur")]
    assert slurs == [("start", "2"), ("stop", "2")]


def test_a_rest_keeps_its_tuplet_and_slur_ends(tmp_path):
    tm = "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
    def triplet(step, extra):
        return n(step, 5, 2, type_="eighth").replace("</type>", "</type>" + tm).replace(
            "</note>", f"<notations>{extra}</notations></note>")
    body = (triplet("C", '<tuplet type="start"/><slur type="start" number="1"/>') + triplet("D", "")
            + triplet("E", '<tuplet type="stop"/><slur type="stop" number="1"/>'))
    text = xml_score([body + n("C", 5, 6, type_="half")], "<divisions>6</divisions>" + TREBLE[24:])
    result, dst = run(tmp_path, text, delete_note, note_id=0)
    rest = note_els(dst)[0]
    assert rest.find("rest") is not None and rest.find("time-modification") is not None
    assert [c.tag for c in rest.find("notations")] == ["tuplet", "slur"]


def test_deleting_a_chord_member_hands_its_slur_to_the_chord(tmp_path):
    member = n("E", 4, chord=True).replace("</note>", slur("start") + "</note>")
    end = n("G", 4).replace("</note>", slur("stop") + "</note>")
    result, dst = run(tmp_path, xml_score([n("C", 4) + member + end], TREBLE), delete_note, note_id=1)
    assert note_els(dst)[0].find("notations/slur").get("type") == "start"


# --- two broken tie chains joined by an edit ---

def test_joining_two_tie_chains_maps_both_ids_to_one(tmp_path):
    # C5 ties out, but the next note is D5 (a misread): two notes. Moving the D5 down joins them.
    text = xml_score([n("C", 5, 2, tie="start") + n("D", 5, 2, tie="stop") + n("E", 5)], TREBLE)
    result, dst = run(tmp_path, text, move_note, note_id=1, steps=-1, changed={1}, merged=True)
    # Ids are element indexes: the D5's element is now a continuation, the E5 keeps 2.
    assert result.id_map == {0: 0, 1: 0, 2: 2}
    assert read_score(dst).by_id(0).duration == 4


# --- reporting what a whole-part key or clef replaced ---

def test_set_key_reports_replacing_key_changes(tmp_path):
    change = "<attributes><key><fifths>2</fifths></key></attributes>"
    text = xml_score([n("C", 5, 4), change + n("F", 4, 4, alter=1)], TREBLE + "<key><fifths>0</fifths></key>")
    result, dst = run(tmp_path, text, set_key, fifths=-1, changed={1})
    assert result.replaced_key_changes is True and result.replaced_clef_changes is False
    # A key repeated with the same fifths is not a change.
    same = "<attributes><key><fifths>0</fifths></key></attributes>"
    text = xml_score([n("C", 5, 4), same + n("B", 4, 4)], TREBLE + "<key><fifths>0</fifths></key>")
    result, dst = run(tmp_path, text, set_key, fifths=-1, changed={1})
    assert result.replaced_key_changes is False


def test_set_clef_reports_replacing_clef_changes(tmp_path):
    later = "<attributes><clef><sign>F</sign><line>4</line></clef></attributes>"
    text = xml_score([n("E", 4, 4), later + n("G", 2, 4)], TREBLE)
    result, dst = run(tmp_path, text, set_clef, sign="G", line=2, octave_change=-1, changed={0, 1})
    assert result.replaced_clef_changes is True and result.replaced_key_changes is False
    result, dst = run(tmp_path, xml_score([n("E", 4, 4)], TREBLE), set_clef, sign="F", line=4, changed={0})
    assert result.replaced_clef_changes is False


def test_handing_over_does_not_double_an_end_the_chord_already_has(tmp_path):
    tuplet = '<notations><tuplet type="start" number="1"/></notations>'
    tm = "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
    def note(step, chord=False, extra=tuplet):
        return n(step, 4, 2, chord=chord, type_="eighth").replace("</type>", "</type>" + tm).replace(
            "</note>", extra + "</note>")
    body = (note("C") + note("E", chord=True) + note("G", chord=True)
            + note("D", extra="") + note("E", extra='<notations><tuplet type="stop" number="1"/></notations>'))
    text = xml_score([body], "<divisions>6</divisions>" + TREBLE[24:])
    result, dst = run(tmp_path, text, delete_note, note_id=1)
    head = note_els(dst)[0]
    assert [(t.get("type"), t.get("number")) for t in head.iter("tuplet")] == [("start", "1")]
    result, dst = run(tmp_path, text, delete_note, note_id=0)  # the head goes; E takes its place
    assert [(t.get("type"), t.get("number")) for t in note_els(dst)[0].iter("tuplet")] == [("start", "1")]
