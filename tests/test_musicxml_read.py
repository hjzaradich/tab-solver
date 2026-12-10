import zipfile
import xml.etree.ElementTree as ET
from fractions import Fraction
import pytest
from helpers import mxl_bytes, xml_note as n, xml_score
from tabsolver.musicxml import _tie_chains, read_score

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

def test_a_part_reading_says_whether_the_part_declares_its_octave(tmp_path):
    from tabsolver.musicxml import read_part
    attrs = "<divisions>1</divisions><transpose><chromatic>0</chromatic><octave-change>-1</octave-change></transpose>"
    with_tr, plain = tmp_path / "with_transpose.musicxml", tmp_path / "no_transpose.musicxml"
    with_tr.write_text(xml_score([n("E", 3)], attrs), encoding="utf-8")
    octave_clef = "<divisions>1</divisions><clef><sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change></clef>"
    plain.write_text(xml_score([n("E", 3)], octave_clef), encoding="utf-8")
    assert read_part(with_tr).transposed is True
    assert read_part(plain).transposed is False  # a clef alone is not a <transpose>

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


# --- Unreadable files: one error type (ValueError) with a short plain message ---

CONTAINER = '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>'

def write_mxl(path, files):
    """Write a zip at ``path`` holding ``files`` (name -> text)."""
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path

def test_malformed_xml_is_a_value_error(tmp_path):
    with pytest.raises(ValueError, match="^not valid XML$"):
        load(tmp_path, "hello")

def test_mxl_that_is_not_a_zip(tmp_path):
    p = tmp_path / "s.mxl"
    p.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="^not a valid compressed MusicXML file$"):
        read_score(p)

def test_mxl_without_container(tmp_path):
    p = write_mxl(tmp_path / "s.mxl", {"score.xml": xml_score([n("C", 4)])})
    with pytest.raises(ValueError, match="^not a valid compressed MusicXML file$"):
        read_score(p)

def test_mxl_rootfile_missing_from_zip(tmp_path):
    p = write_mxl(tmp_path / "s.mxl", {"META-INF/container.xml": CONTAINER})
    with pytest.raises(ValueError, match="^not a valid compressed MusicXML file$"):
        read_score(p)

def test_mxl_with_malformed_inner_score(tmp_path):
    p = write_mxl(tmp_path / "s.mxl", {"META-INF/container.xml": CONTAINER, "score.xml": "<oops"})
    with pytest.raises(ValueError, match="^not valid XML$"):
        read_score(p)

def test_mxl_inner_file_named_after_the_piece(tmp_path):
    # Audiveris writes <name>.xml inside the .mxl.
    container = '<container><rootfiles><rootfile full-path="Scan.xml"/></rootfiles></container>'
    p = write_mxl(tmp_path / "Scan.mxl", {"META-INF/container.xml": container,
                                          "Scan.xml": xml_score([n("E", 4)])})
    assert read_score(p, default_octave_shift=-1).notes[0].pitch == 52

@pytest.mark.parametrize("pitch", [
    "<pitch><octave>4</octave></pitch>",                                # no step
    "<pitch><step>C</step></pitch>",                                    # no octave
    "<pitch><step>H</step><octave>4</octave></pitch>",                  # not a step
    "<pitch><step>C</step><octave>four</octave></pitch>",               # non-numeric octave
    "<pitch><step>C</step><alter>x</alter><octave>4</octave></pitch>",  # non-numeric alter
])
def test_unusable_pitch(tmp_path, pitch):
    with pytest.raises(ValueError, match="^a note has no usable pitch$"):
        load(tmp_path, xml_score([f"<note>{pitch}<duration>1</duration></note>"]))

@pytest.mark.parametrize("duration", ["", "<duration>x</duration>", "<duration>-1</duration>"])
def test_unusable_note_duration(tmp_path, duration):
    body = f"<note><pitch><step>C</step><octave>4</octave></pitch>{duration}</note>"
    with pytest.raises(ValueError, match="^a note has no usable duration$"):
        load(tmp_path, xml_score([body]))

def test_rest_without_duration(tmp_path):
    with pytest.raises(ValueError, match="^a note has no usable duration$"):
        load(tmp_path, xml_score(["<note><rest/></note>"]))

def test_grace_note_needs_no_duration(tmp_path):
    assert load(tmp_path, xml_score([n("D", 4, grace=True) + n("E", 4)])).notes[0].grace

@pytest.mark.parametrize("tag", ["backup", "forward"])
def test_unusable_backup_or_forward(tmp_path, tag):
    with pytest.raises(ValueError, match=f"^a <{tag}> has no usable duration$"):
        load(tmp_path, xml_score([n("C", 4) + f"<{tag}><duration>x</duration></{tag}>"]))

@pytest.mark.parametrize("divisions", ["two", "0", "-2"])
def test_unusable_divisions(tmp_path, divisions):
    with pytest.raises(ValueError, match="^<divisions> is not a usable number$"):
        load(tmp_path, xml_score([n("C", 4)], f"<divisions>{divisions}</divisions>"))

def test_unusable_transpose(tmp_path):
    attrs = "<divisions>1</divisions><transpose><chromatic>up</chromatic></transpose>"
    with pytest.raises(ValueError, match="^a <transpose> has no usable number$"):
        load(tmp_path, xml_score([n("C", 4)], attrs))

@pytest.mark.parametrize("kw", [{"method": 9}, {"encrypted": True}], ids=["deflate64", "encrypted"])
def test_unreadable_zip_members(tmp_path, kw):
    p = tmp_path / "s.mxl"
    p.write_bytes(mxl_bytes(xml_score([n("C", 4)]), **kw))
    with pytest.raises(ValueError, match="^not a valid compressed MusicXML file$"):
        read_score(p)

def test_unknown_declared_encoding(tmp_path):
    p = tmp_path / "s.musicxml"
    p.write_bytes(xml_score([n("C", 4)]).replace('encoding="UTF-8"', 'encoding="x-nonexistent"').encode())
    with pytest.raises(ValueError, match="^the file's text encoding is not supported$"):
        read_score(p)

def test_unknown_declared_encoding_inside_mxl(tmp_path):
    p = tmp_path / "s.mxl"
    p.write_bytes(mxl_bytes(xml_score([n("C", 4)]).replace('encoding="UTF-8"', 'encoding="x-nonexistent"')))
    with pytest.raises(ValueError, match="^the file's text encoding is not supported$"):
        read_score(p)

@pytest.mark.parametrize("divisions", ["1e9", "1E2", "1e1000000000", "1_000", "nan", "inf"])
def test_divisions_must_be_plain_numbers(tmp_path, divisions):
    # An exponent would let a file make Python compute a gigantic power (an effective hang).
    with pytest.raises(ValueError, match="^<divisions> is not a usable number$"):
        load(tmp_path, xml_score([n("C", 4)], f"<divisions>{divisions}</divisions>"))

def test_durations_must_be_plain_numbers(tmp_path):
    body = "<note><pitch><step>C</step><octave>4</octave></pitch><duration>1e1000000000</duration></note>"
    with pytest.raises(ValueError, match="^a note has no usable duration$"):
        load(tmp_path, xml_score([body]))

def test_decimal_and_fraction_numbers_still_read(tmp_path):
    s = load(tmp_path, xml_score([n("C", 4, dur="1.5") + n("D", 4, dur="+.5")], "<divisions>1.0</divisions>"))
    assert [(x.onset, x.duration) for x in s.notes] == [(0, Fraction(3, 2)), (Fraction(3, 2), Fraction(1, 2))]

def test_missing_file_stays_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_score(tmp_path / "gone.musicxml")
    with pytest.raises(FileNotFoundError):
        read_score(tmp_path / "gone.mxl")


# --- Tie chains ---

def test_zero_duration_tied_notes_do_not_swallow_each_other(tmp_path):
    text = xml_score([n("C", 4, dur=0, tie="both") + n("C", 4, dur=0, tie="both", chord=True)])
    s = load(tmp_path, text)
    assert [(x.id, x.pitch, x.onset, x.duration) for x in s.notes] == [(0, 60, 0, 0), (1, 60, 0, 0)]
    part = ET.fromstring(text).find("part")
    pitched = [e for e in part.iter("note") if e.find("pitch") is not None]
    assert _tie_chains(part) == [[pitched[0]], [pitched[1]]]

def test_tie_chains_cover_every_pitched_note_once_in_order():
    bar1 = (n("C", 4, dur=2, tie="start") + n("E", 4, dur=2, chord=True)
            + n("C", 4, dur=2, tie="stop") + n("G", 4, dur=2, chord=True, tie="start")
            + "<backup><duration>4</duration></backup>" + n("A", 3, dur=4, voice=2, tie="start"))
    bar2 = (n("G", 4, dur=1, tie="stop") + "<note><rest/><duration>1</duration></note>"
            + n("B", 4, dur=2) + "<backup><duration>4</duration></backup>"
            + n("A", 3, dur=4, voice=2, tie="stop"))
    part = ET.fromstring(xml_score([bar1, bar2])).find("part")
    pitched = [e for e in part.iter("note") if e.find("pitch") is not None]
    ids = {id(e): i for i, e in enumerate(pitched)}
    chains = [[ids[id(e)] for e in chain] for chain in _tie_chains(part)]
    assert chains == [[0, 2], [1], [3, 5], [4, 7], [6]]
    assert sorted(i for c in chains for i in c) == list(range(len(pitched)))


# --- Timing regressions ---

def test_measure_without_number_uses_its_position(tmp_path):
    text = xml_score([n("C", 4), n("D", 4), n("E", 4)]).replace(' number="2"', "")
    assert [x.measure for x in load(tmp_path, text).notes] == ["1", "2", "3"]
    text = xml_score([n("C", 4), n("D", 4)]).replace(' number="1"', ' number=""')
    assert [x.measure for x in load(tmp_path, text).notes] == ["1", "2"]

def test_forward_moves_the_cursor(tmp_path):
    s = load(tmp_path, xml_score([n("C", 4) + "<forward><duration>2</duration></forward>" + n("D", 4)]))
    assert [(x.onset, x.beat) for x in s.notes] == [(0, 1), (3, 4)]

def test_short_second_voice_does_not_shorten_the_bar(tmp_path):
    bar1 = (n("C", 4) + n("D", 4) + n("E", 4) + n("F", 4)
            + "<backup><duration>4</duration></backup>" + n("C", 3, dur=2, voice=2))
    g = load(tmp_path, xml_score([bar1, n("G", 4)])).notes[-1]
    assert (g.pitch, g.onset, g.measure, g.beat) == (67, 4, "2", 1)

def test_pickup_measure_starts_at_beat_one(tmp_path):
    text = xml_score([n("G", 4), n("C", 5) + n("D", 5)]).replace(
        'number="1"', 'number="0" implicit="yes"', 1)
    assert [(x.measure, x.beat, x.onset) for x in load(tmp_path, text).notes] == [
        ("0", 1, 0), ("2", 1, 1), ("2", 2, 2)]

def test_divisions_change_mid_piece(tmp_path):
    bar2 = "<attributes><divisions>4</divisions></attributes>" + n("D", 4, dur=2) + n("E", 4, dur=4)
    s = load(tmp_path, xml_score([n("C", 4, dur=1), bar2]))
    assert [(x.onset, x.duration, x.beat) for x in s.notes] == [
        (0, 1, 1), (1, Fraction(1, 2), 1), (Fraction(3, 2), 1, Fraction(3, 2))]

def test_tie_across_voices(tmp_path):
    body = (n("C", 4, tie="start") + n("D", 4) + "<backup><duration>2</duration></backup>"
            + n("E", 4, voice=2) + n("C", 4, voice=2, tie="stop"))
    s = load(tmp_path, xml_score([body]))
    assert sorted((x.id, x.pitch, x.onset, x.duration) for x in s.notes) == [
        (0, 60, 0, 2), (1, 62, 1, 1), (2, 64, 0, 1)]
