"""The exported file: the notation staff, and below it a TAB staff with the solver's frets."""
import dataclasses
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from helpers import TWO_PART_SCORE, xml_note as n, xml_score, xml_tab
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_score, read_tab, write_tab
from tabsolver.solver import solve

G = PRESETS["guitar"]
TRANSPOSED = "<divisions>1</divisions><transpose><chromatic>0</chromatic><octave-change>-1</octave-change></transpose>"


def export(tmp_path, measures, inst=G, attributes="<divisions>1</divisions>", octave_shift=None):
    src, dst = tmp_path / "in.musicxml", tmp_path / "out.musicxml"
    src.write_text(xml_score(measures, attributes=attributes), encoding="utf-8")
    score = read_score(src, octave_shift=octave_shift, default_octave_shift=inst.written_octave_shift)
    solution = solve(score, inst)
    write_tab(src, dst, solution, inst, octave_shift=octave_shift)
    return src, dst, ET.parse(dst).getroot(), solution


def staff(root, number):
    return [x for x in root.iter("note") if (x.findtext("staff") or "1") == str(number)]


def tab(note_el):
    return note_el.findtext("notations/technical/string"), note_el.findtext("notations/technical/fret")


def octave(root):
    return [(t.findtext("chromatic"), t.findtext("octave-change")) for t in root.iter("transpose")]


def test_the_part_gets_a_tab_staff_tuned_like_the_instrument(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("D", 4) + n("E", 4)])
    assert root.findtext(".//staves") == "2"
    assert root.find(".//clef[@number='2']").findtext("sign") == "TAB"
    details = root.find(".//staff-details[@number='2']")
    assert details.findtext("staff-lines") == "6"
    assert [(t.get("line"), t.findtext("tuning-step"), t.findtext("tuning-octave"))
            for t in details.findall("staff-tuning")] == \
        [("1", "E", "2"), ("2", "A", "2"), ("3", "D", "3"), ("4", "G", "3"), ("5", "B", "3"), ("6", "E", "4")]
    assert [c.tag for c in root.find(".//attributes")] == ["divisions", "staves", "clef", "staff-details", "transpose"]


def test_the_frets_are_on_the_tab_staff_and_nowhere_else(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("D", 4) + n("E", 4)])
    assert [tab(x) for x in staff(root, 2)] == [("5", "3"), ("4", "0"), ("4", "2")]
    assert [tab(x) for x in staff(root, 1)] == [(None, None)] * 3
    assert root.find(".//backup").findtext("duration") == "3"


def test_the_export_reads_back_as_the_same_score_and_the_same_tab(tmp_path):
    src, dst, _, solution = export(tmp_path, [n("C", 4) + n("E", 4, chord=True) + n("G", 4, dur=2)])
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


def test_two_voices_keep_their_time(tmp_path):
    bar = n("E", 5, dur=2) + n("F", 5, dur=2) + "<backup><duration>4</duration></backup>" + n("C", 4, dur=4, voice=2)
    src, dst, root, _ = export(tmp_path, [bar])
    assert [b.findtext("duration") for b in root.iter("backup")] == ["4", "4", "4"]
    assert sorted({x.findtext("voice") for x in staff(root, 2)}) == ["5", "6"]
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)


def test_an_unplaced_lone_note_is_a_rest_on_the_tab_staff(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("C", 9)])
    second = staff(root, 2)[1]
    assert second.find("rest") is not None and second.findtext("duration") == "1" and second.find("notations") is None
    assert staff(root, 1)[1].findtext("pitch/octave") == "9"            # the note itself stays


def test_an_unplaced_chord_note_is_left_out_and_the_next_one_leads(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 9, dur=2) + n("E", 4, dur=2, chord=True) + n("G", 4, dur=2)])
    lower = staff(root, 2)
    assert [x.findtext("pitch/step") for x in lower] == ["E", "G"]
    assert lower[0].find("chord") is None and lower[0].findtext("duration") == "2"


def test_a_capo_raises_the_tuning_not_the_frets(tmp_path):
    _, _, root, _ = export(tmp_path, [n("A", 4)], inst=dataclasses.replace(G, capo=2))
    lowest = root.find(".//staff-details/staff-tuning[@line='1']")
    assert (lowest.findtext("tuning-step"), lowest.findtext("tuning-alter"), lowest.findtext("tuning-octave")) == ("F", "1", "2")
    assert root.find(".//staff-details/capo") is None
    assert tab(staff(root, 2)[0]) == ("3", "0")              # the open third string under the capo


def test_the_octave_the_solver_used_is_declared(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4)])            # plain treble: read an octave down
    assert octave(root) == [("0", "-1")]


def test_an_octave_of_zero_is_written_down_too(tmp_path):
    src, dst, root, _ = export(tmp_path, [n("C", 4)], octave_shift=0)
    assert octave(root) == [("0", "0")]
    assert read_score(dst, default_octave_shift=-1) == read_score(src, octave_shift=0)


def test_a_file_that_already_says_its_octave_is_not_touched(tmp_path):
    octave_clef = ("<divisions>1</divisions><clef><sign>G</sign><line>2</line>"
                   "<clef-octave-change>-1</clef-octave-change></clef>")
    _, _, root, _ = export(tmp_path, [n("C", 3)], attributes=octave_clef)
    assert octave(root) == []
    _, _, root, _ = export(tmp_path, [n("C", 4)], attributes=TRANSPOSED)
    assert octave(root) == [("0", "-1")]


def test_an_octave_set_by_hand_replaces_what_the_file_said(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 4)], attributes=TRANSPOSED, octave_shift=0)
    assert octave(root) == [("0", "0")]


def test_tied_grace_and_tuplet_notes_keep_what_makes_them_so(tmp_path):
    triplet = "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
    bar = (n("D", 4, grace=True) + n("C", 4, dur=2, tie="start") + n("C", 4, dur=2, tie="stop")
           + n("E", 4, dur=2).replace("</note>", triplet + "</note>"))
    _, _, root, _ = export(tmp_path, [bar], attributes="<divisions>2</divisions>")
    lower = staff(root, 2)
    assert lower[0].find("grace") is not None
    assert [t.get("type") for t in lower[1].findall("tie")] == ["start"] and tab(lower[1]) == tab(lower[2])
    assert lower[3].find("time-modification") is not None


def test_a_piano_part_gets_a_third_staff(tmp_path):
    attrs = ('<divisions>1</divisions><staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef>'
             '<clef number="2"><sign>F</sign><line>4</line></clef>')
    bar = n("E", 4, dur=4, staff=1) + "<backup><duration>4</duration></backup>" + n("G", 3, dur=4, voice=5, staff=2)
    _, _, root, _ = export(tmp_path, [bar], attributes=attrs)
    assert root.findtext(".//staves") == "3" and root.find(".//clef[@number='3']").findtext("sign") == "TAB"
    assert sorted(x.findtext("voice") for x in staff(root, 3)) == ["10", "9"]
    assert all(tab(x) != (None, None) for x in staff(root, 3))


def test_a_part_that_is_already_tab_keeps_its_one_staff(tmp_path):
    attrs = "<divisions>1</divisions><clef><sign>TAB</sign><line>5</line></clef>"
    _, _, root, _ = export(tmp_path, [n("C", 4) + n("D", 4)], attributes=attrs)
    assert root.find(".//staves") is None and len(root.findall(".//clef")) == 1
    assert [tab(x) for x in root.iter("note")] == [("5", "3"), ("4", "0")]


def test_a_bass_has_four_lines(tmp_path):
    _, _, root, _ = export(tmp_path, [n("C", 3)], inst=PRESETS["bass-4"])
    assert root.findtext(".//staff-details/staff-lines") == "4"


def test_a_time_unit_that_changes_inside_a_bar_is_refused(tmp_path):
    bar = n("C", 4) + "<attributes><divisions>2</divisions></attributes>" + n("D", 4, dur=2)
    with pytest.raises(ValueError, match="the time unit changes inside bar 1"):
        export(tmp_path, [bar])


LINKED_ATTRS = ('<divisions>1</divisions><staves>2</staves>'
                '<clef number="1"><sign>G</sign><line>2</line></clef>'
                '<clef number="2"><sign>TAB</sign><line>5</line></clef>'
                '<staff-details number="2"><staff-lines>6</staff-lines></staff-details>')


def test_a_source_with_its_own_tab_staff_gets_exactly_one(tmp_path):
    upper = "".join(n(s, 4, staff=1) for s in "EFGA")
    lower = "".join(xml_tab(n(s, 4, staff=2, voice=5), 2, f) for s, f in zip("EFGA", (5, 6, 8, 10)))
    src, dst, root, solution = export(tmp_path, [upper + "<backup><duration>4</duration></backup>" + lower],
                                      attributes=LINKED_ATTRS)
    assert [s.text for s in root.iter("staves")] == ["2"]
    assert [c.findtext("sign") for c in root.iter("clef")] == ["G", "TAB"]
    assert len(staff(root, 1)) == 4 and len(staff(root, 2)) == 4
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


def test_other_parts_are_untouched(tmp_path):
    src, dst = tmp_path / "two_parts.musicxml", tmp_path / "two_parts_out.musicxml"
    src.write_text(TWO_PART_SCORE.format(p1=n("E", 4), p2=n("C", 3)), encoding="utf-8")
    solution = solve(read_score(src, part=1, default_octave_shift=-1), G)
    write_tab(src, dst, solution, G, part=1)
    first, second = ET.parse(dst).getroot().findall("part")
    assert first.find(".//staves") is None and all(c.findtext("sign") != "TAB" for c in first.iter("clef"))
    assert first.find(".//transpose") is None and first.find(".//technical") is None
    assert second.findtext(".//staves") == "2"
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)


LEFT_REPEAT = '<barline location="left"><bar-style>heavy-light</bar-style><repeat direction="forward"/></barline>'
CLOSING = '<barline location="right"><bar-style>light-heavy</bar-style><repeat direction="backward"/></barline>'


def test_bars_with_barlines_export_and_read_back(tmp_path):
    src, dst = tmp_path / "barlines_in.musicxml", tmp_path / "barlines_out.musicxml"
    text = xml_score([n("C", 4) + n("D", 4), n("E", 4) + n("F", 4) + CLOSING]).replace(
        '<measure number="1"><attributes>', f'<measure number="1">{LEFT_REPEAT}<attributes>')
    src.write_text(text, encoding="utf-8")
    solution = solve(read_score(src, default_octave_shift=-1), G)
    write_tab(src, dst, solution, G)
    first, last = ET.parse(dst).getroot().findall(".//measure")
    assert list(first)[0].tag == "barline" and list(first)[0].get("location") == "left"
    # The tab staff's material comes after the bar's own notes and before the closing barline.
    assert [c.tag + "@" + (c.findtext("staff") or "1") for c in last] == \
        ["note@1", "note@1", "backup@1", "note@2", "note@2", "barline@1"]
    assert read_score(dst, default_octave_shift=-1) == read_score(src, default_octave_shift=-1)
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}


_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_FIXTURES = Path(__file__).parent / "fixtures"
_PIECES = [_FIXTURES / "study.musicxml", *sorted((Path(__file__).parent / "reference" / "guitar").glob("*.musicxml"))]


def _midi(el, step="step", alter="alter", octave="octave"):
    return 12 * (int(el.findtext(octave)) + 1) + _SEMITONE[el.findtext(step)] + int(el.findtext(alter) or 0)


@pytest.mark.parametrize("octave_shift", [None, 0, -1])
@pytest.mark.parametrize("capo", [0, 2, 5])
@pytest.mark.parametrize("piece", _PIECES, ids=lambda p: p.stem)
def test_every_tab_note_sounds_the_pitch_of_its_note(tmp_path, piece, capo, octave_shift):
    # As another program reads the export: a note sounds its written pitch plus the part's
    # <transpose>, and a tab note sounds its string's tuning (<staff-tuning>) plus its fret.
    inst = dataclasses.replace(G, capo=capo)
    dst = tmp_path / "pitch_check.musicxml"
    score = read_score(piece, octave_shift=octave_shift, default_octave_shift=inst.written_octave_shift)
    solution = solve(score, inst)
    write_tab(piece, dst, solution, inst, octave_shift=octave_shift)
    part = ET.parse(dst).getroot().find("part")
    transpose = part.find(".//transpose")  # none when the file's clef already says it (8vb)
    shift = 0 if transpose is None else (int(transpose.findtext("chromatic") or 0)
                                         + 12 * int(transpose.findtext("octave-change") or 0))
    details = [d for d in part.iter("staff-details") if d.find("staff-tuning") is not None]
    assert len(details) == 1
    lines = {int(t.get("line")): _midi(t, "tuning-step", "tuning-alter", "tuning-octave")
             for t in details[0].findall("staff-tuning")}
    on_tab = [x for x in part.iter("note")
              if x.find("pitch") is not None and x.findtext("staff") == details[0].get("number")]
    assert on_tab
    for x in on_tab:
        string, fret = int(x.findtext("notations/technical/string")), int(x.findtext("notations/technical/fret"))
        assert lines[len(lines) - string + 1] + fret == _midi(x.find("pitch")) + shift
    assert read_score(dst, default_octave_shift=inst.written_octave_shift) == score
    assert read_tab(dst) == {i: (p.string, p.fret) for i, p in solution.placements.items()}
