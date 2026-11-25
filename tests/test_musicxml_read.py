import zipfile
from fractions import Fraction
import pytest
from helpers import xml_note as n, xml_score
from tabsolver.musicxml import read_score

def load(tmp_path, text, **kw):
    p = tmp_path / "s.musicxml"
    p.write_text(text)
    return read_score(p, **kw)

def test_reads_pitches_onsets_and_beats(tmp_path):
    s = load(tmp_path, xml_score([n("C", 4) + n("D", 4), n("F", 4, alter=1)]))
    assert [(x.id, x.pitch, x.onset) for x in s.notes] == [(0, 60, 0), (1, 62, 1), (2, 66, 2)]
    assert (s.notes[2].measure, s.notes[2].beat) == ("2", 1)
    assert s.notes[1].beat == 2

def test_divisions_scale_durations(tmp_path):
    s = load(tmp_path, xml_score([n("C", 4, dur=1) + n("D", 4, dur=3)], "<divisions>2</divisions>"))
    assert [x.duration for x in s.notes] == [Fraction(1, 2), Fraction(3, 2)]
    assert s.notes[1].onset == Fraction(1, 2)

def test_chord_and_backup(tmp_path):
    body = n("C", 4) + n("E", 4, chord=True) + n("D", 4) + "<backup><duration>2</duration></backup>" + n("C", 3, dur=2, voice=2)
    s = load(tmp_path, xml_score([body]))
    assert sorted((x.pitch, x.onset) for x in s.notes) == [(48, 0), (60, 0), (62, 1), (64, 0)]

def test_rests_are_skipped(tmp_path):
    s = load(tmp_path, xml_score(["<note><rest/><duration>1</duration></note>" + n("C", 4)]))
    assert [(x.id, x.onset) for x in s.notes] == [(0, 1)]

def test_ties_merge(tmp_path):
    s = load(tmp_path, xml_score([n("C", 4, dur=4, tie="start"), n("C", 4, dur=2, tie="stop") + n("D", 4)]))
    assert [(x.id, x.pitch, x.onset, x.duration) for x in s.notes] == [(0, 60, 0, 6), (2, 62, 6, 1)]

def test_tie_chain_through_both(tmp_path):
    s = load(tmp_path, xml_score([n("C", 4, tie="start") + n("C", 4, tie="both") + n("C", 4, tie="stop")]))
    assert [(x.id, x.duration) for x in s.notes] == [(0, 3)]

def test_grace_note(tmp_path):
    s = load(tmp_path, xml_score([n("D", 4, grace=True) + n("E", 4)]))
    assert [(x.grace, x.duration, x.onset) for x in s.notes] == [(True, 0, 0), (False, 1, 0)]

def test_default_octave_shift_applies_without_clef_or_transpose(tmp_path):
    s = load(tmp_path, xml_score([n("E", 3)]), default_octave_shift=-1)
    assert s.notes[0].pitch == 40

def test_transpose_element_wins_over_default(tmp_path):
    attrs = "<divisions>1</divisions><transpose><chromatic>0</chromatic><octave-change>-1</octave-change></transpose>"
    assert load(tmp_path, xml_score([n("E", 3)], attrs), default_octave_shift=0).notes[0].pitch == 40

def test_octave_clef_means_pitches_already_sound(tmp_path):
    attrs = "<divisions>1</divisions><clef><sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change></clef>"
    assert load(tmp_path, xml_score([n("E", 2)], attrs), default_octave_shift=-1).notes[0].pitch == 40

def test_explicit_octave_shift_wins(tmp_path):
    attrs = "<divisions>1</divisions><transpose><chromatic>0</chromatic><octave-change>-1</octave-change></transpose>"
    assert load(tmp_path, xml_score([n("E", 3)], attrs), octave_shift=0).notes[0].pitch == 52

def test_non_integer_alter_rejected(tmp_path):
    body = "<note><pitch><step>C</step><alter>0.5</alter><octave>4</octave></pitch><duration>1</duration></note>"
    with pytest.raises(ValueError):
        load(tmp_path, xml_score([body]))

def test_reads_mxl(tmp_path):
    p = tmp_path / "s.mxl"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("META-INF/container.xml",
                   '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
        z.writestr("score.xml", xml_score([n("C", 4)]))
    assert read_score(p).notes[0].pitch == 60

def test_timewise_rejected(tmp_path):
    with pytest.raises(ValueError, match="score-timewise"):
        load(tmp_path, "<score-timewise/>")

def test_bad_part_index(tmp_path):
    with pytest.raises(ValueError):
        load(tmp_path, xml_score([n("C", 4)]), part=3)
