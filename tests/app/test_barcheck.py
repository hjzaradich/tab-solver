"""The check that finds bars of a scan which do not add up to their time signature."""

import sys
from pathlib import Path

import pytest

from tabapp.barcheck import UnevenBar, bar_hints, uneven_bars
from tabapp.session import Session
from tabapp.settings import Settings
from tabapp.viewmodel import build_score_view
from tabsolver.instrument import PRESETS
from tabsolver.musicxml import read_notation, read_score
from tabsolver.solver import solve
from tests.helpers import xml_note, xml_rest, xml_score

FOUR_FOUR = "<divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>"
FULL = "".join(xml_note("C", 5) for _ in range(4))        # four quarter notes in voice 1
THREE = "".join(xml_note("C", 5) for _ in range(3))       # one beat short
BACK = "<backup><duration>{}</duration></backup>"
MARK = "Such a bar has ≠ after its number above the tab."


def check(tmp_path, measures, attributes=FOUR_FOUR):
    """``uneven_bars`` of a one-part score with these measure bodies."""
    path = tmp_path / "barcheck.musicxml"
    path.write_text(xml_score(measures, attributes), encoding="utf-8")
    return uneven_bars(read_notation(path))


def bass(*items):
    """Voice 2 after a backup over voice 1: ``("E", 3, 2)`` is a note, an int a rest of that length."""
    return "".join(xml_rest(i, voice=2) if isinstance(i, int) else xml_note(i[0], i[1], i[2], voice=2)
                   for i in items)


def test_bars_that_add_up_are_not_listed(tmp_path):
    two_voices = FULL + BACK.format(4) + bass(("E", 3, 2), ("E", 3, 1), 1)
    assert check(tmp_path, [FULL, two_voices, FULL]) == {}


def test_a_short_bar_is_listed(tmp_path):
    assert check(tmp_path, [FULL, THREE, FULL]) == {
        "2": UnevenBar("Bar 2 adds up to 3 beats, not 4.", rest_only=False)}


def test_a_long_bar_is_listed(tmp_path):
    assert check(tmp_path, [FULL, FULL + xml_note("D", 5), FULL]) == {
        "2": UnevenBar("Bar 2 adds up to 5 beats, not 4.", rest_only=False)}


def test_one_beat_is_singular(tmp_path):
    assert check(tmp_path, [FULL, xml_note("C", 5), FULL])["2"].message == "Bar 2 adds up to 1 beat, not 4."


def test_a_voice_that_misses_a_note_while_the_other_sounds(tmp_path):
    # The owner's bar 6 as homr read it: the melody's last note is missing, the bass still sounds.
    bar = THREE + BACK.format(3) + bass(("E", 3, 2), ("A", 3, 2))
    assert check(tmp_path, [FULL, bar, FULL]) == {
        "2": UnevenBar("Bar 2: a voice adds up to 3 beats, not 4.", rest_only=False)}


def test_a_voice_that_stops_early_where_the_other_rests_is_only_a_missing_rest(tmp_path):
    # The owner's bar 8: both voices end with a rest on beat 4, and one of the two was not read.
    bar = THREE + xml_rest(1) + BACK.format(4) + bass(("E", 3, 2), ("E", 3, 1))
    assert check(tmp_path, [FULL, bar, FULL]) == {
        "2": UnevenBar("Bar 2: a voice adds up to 3 beats, not 4.", rest_only=True)}


def test_stopping_two_beats_early_needs_two_beats_of_rest_in_the_other_voice(tmp_path):
    melody = xml_note("C", 5, 2) + xml_rest(1) + xml_note("D", 5)  # sounds again on beat 4
    bar = melody + BACK.format(4) + bass(("E", 3, 2))
    assert check(tmp_path, [FULL, bar, FULL])["2"].rest_only is False
    resting = xml_note("C", 5, 2) + xml_rest(2) + BACK.format(4) + bass(("E", 3, 2))
    assert check(tmp_path, [FULL, resting, FULL])["2"].rest_only is True


def test_a_note_held_into_the_gap_is_not_a_rest(tmp_path):
    bar = xml_note("C", 5, 4) + BACK.format(4) + bass(("E", 3, 2), ("E", 3, 1))
    assert check(tmp_path, [FULL, bar, FULL])["2"].rest_only is False


def test_a_voice_that_starts_late_is_not_only_a_missing_rest(tmp_path):
    # Audiveris writes <forward> where it found nothing at the start of a voice.
    late = "<forward><duration>1</duration></forward>" + bass(("E", 3, 2))
    bar = THREE + xml_rest(1) + BACK.format(4) + late
    assert check(tmp_path, [FULL, bar, FULL]) == {
        "2": UnevenBar("Bar 2: a voice adds up to 2 beats, not 4.", rest_only=False)}


def test_a_voice_that_is_too_long_is_never_only_a_missing_rest(tmp_path):
    bar = FULL + BACK.format(4) + bass(("E", 3, 2), ("E", 3, 2), ("E", 3, 1))
    assert check(tmp_path, [FULL, bar, FULL])["2"] == UnevenBar(
        "Bar 2: a voice adds up to 5 beats, not 4.", rest_only=False)


def test_without_a_complete_voice_nothing_is_only_a_missing_rest(tmp_path):
    bar = THREE + BACK.format(3) + bass(("E", 3, 2))
    assert check(tmp_path, [FULL, bar, FULL]) == {
        "2": UnevenBar("Bar 2: its voices add up to 2 and 3 beats, not 4.", rest_only=False)}


def test_the_notes_of_a_chord_count_once(tmp_path):
    chords = "".join(xml_note("C", 5) + xml_note("E", 5, chord=True) + xml_note("G", 5, chord=True)
                     for _ in range(4))
    assert check(tmp_path, [FULL, chords, FULL]) == {}


def test_grace_notes_count_nothing(tmp_path):
    assert check(tmp_path, [FULL, xml_note("B", 4, grace=True) + FULL, FULL]) == {}


def test_a_whole_bar_rest_fills_its_voice(tmp_path):
    bar = FULL + BACK.format(4) + xml_rest(4, voice=2, measure=True)
    assert check(tmp_path, [FULL, bar, FULL]) == {}


def test_a_pickup_bar_and_the_bar_that_completes_it_are_not_listed(tmp_path):
    assert check(tmp_path, [xml_note("C", 5), FULL, THREE]) == {}
    both_voices = xml_note("C", 5) + BACK.format(1) + bass(("E", 3, 1))
    assert check(tmp_path, [both_voices, FULL, FULL]) == {}


def test_a_first_or_last_bar_whose_voices_disagree_is_listed(tmp_path):
    first = THREE + BACK.format(3) + bass(("E", 3, 2), ("E", 3, 2))
    assert list(check(tmp_path, [first, FULL, FULL])) == ["1"]
    last = THREE + BACK.format(3) + bass(("E", 3, 2), ("A", 3, 2))
    assert list(check(tmp_path, [FULL, FULL, last])) == ["3"]


def test_a_first_or_last_bar_that_is_too_long_is_listed(tmp_path):
    assert list(check(tmp_path, [FULL + xml_note("D", 5), FULL, FULL + xml_note("D", 5)])) == ["1", "3"]


def test_a_bar_split_in_two_by_a_repeat_is_not_listed(tmp_path):
    # An upbeat piece with a repeat in the middle: a bar of 3 beats, then one of 1.
    assert check(tmp_path, [FULL, THREE, xml_note("C", 5), FULL]) == {}
    two_voices = THREE + BACK.format(3) + bass(("E", 3, 2), ("E", 3, 1))
    rest_of_it = xml_note("C", 5) + BACK.format(1) + bass(("E", 3, 1))
    assert check(tmp_path, [FULL, two_voices, rest_of_it, FULL]) == {}


def test_two_short_bars_that_do_not_make_one_bar_are_listed(tmp_path):
    assert list(check(tmp_path, [FULL, THREE, THREE, FULL])) == ["2", "3"]
    # Nor do a short bar and a full one, or halves whose voices disagree.
    assert list(check(tmp_path, [FULL, THREE, FULL, FULL])) == ["2"]
    odd = THREE + BACK.format(3) + bass(("E", 3, 2))
    assert list(check(tmp_path, [FULL, odd, xml_note("C", 5), FULL])) == ["2", "3"]


def test_a_whole_bar_rest_fills_the_bar_whatever_its_written_length(tmp_path):
    three_four = "<divisions>1</divisions><time><beats>3</beats><beat-type>4</beat-type></time>"
    bar = THREE + BACK.format(3) + xml_rest(4, voice=2, measure=True)
    assert check(tmp_path, [THREE, bar, THREE], three_four) == {}
    alone = xml_rest(4, measure=True)
    assert check(tmp_path, [THREE, alone, THREE], three_four) == {}
    # With something else in the voice it is counted like any rest.
    crowded = THREE + BACK.format(3) + xml_rest(4, voice=2, measure=True) + xml_note("E", 3, voice=2)
    assert list(check(tmp_path, [THREE, crowded, THREE], three_four)) == ["2"]


def test_bars_that_share_a_number_are_not_listed(tmp_path):
    # The page knows a bar by its number: a mark on the short bar "2" would show on the full one too.
    def measure(number, body, attributes=""):
        return f'<measure number="{number}">{attributes}{body}</measure>'

    text = ('<?xml version="1.0" encoding="UTF-8"?><score-partwise><part-list><score-part id="P1">'
            '<part-name>Guitar</part-name></score-part></part-list><part id="P1">'
            + measure(1, FULL, f"<attributes>{FOUR_FOUR}</attributes>") + measure(2, FULL)
            + measure(3, THREE) + measure(2, THREE) + measure(5, FULL) + "</part></score-partwise>")
    path = tmp_path / "numbers.musicxml"
    path.write_text(text, encoding="utf-8")
    assert uneven_bars(read_notation(path)) == {
        "3": UnevenBar("Bar 3 adds up to 3 beats, not 4.", rest_only=False)}


def test_a_bar_with_a_note_that_names_no_voice_is_not_listed(tmp_path):
    # Two layers written with <backup> but without <voice>: the count per voice is unknown.
    no_voice = "".join(n.replace("<voice>1</voice>", "") for n in [xml_note("C", 5)] * 4)
    layered = no_voice + BACK.format(4) + xml_note("E", 3, 2).replace("<voice>1</voice>", "")
    assert check(tmp_path, [FULL, layered, FULL]) == {}


def test_no_time_signature_means_no_check(tmp_path):
    assert check(tmp_path, [FULL, THREE, FULL], "<divisions>1</divisions>") == {}


def test_bars_without_notes_or_rests_are_not_listed(tmp_path):
    assert check(tmp_path, [FULL, "", FULL]) == {}


def test_the_time_signature_in_force_is_used(tmp_path):
    three_four = "<attributes><time><beats>3</beats><beat-type>4</beat-type></time></attributes>"
    assert check(tmp_path, [FULL, three_four + THREE, THREE, FULL, THREE]) == {
        "4": UnevenBar("Bar 4 adds up to 4 beats, not 3.", rest_only=False)}


def test_beats_are_counted_in_the_time_signatures_own_unit(tmp_path):
    six_eight = "<divisions>2</divisions><time><beats>6</beats><beat-type>8</beat-type></time>"
    eighths = "".join(xml_note("C", 5, 1) for _ in range(6))
    five = "".join(xml_note("C", 5, 1) for _ in range(5))
    assert check(tmp_path, [eighths, five, eighths], six_eight) == {
        "2": UnevenBar("Bar 2 adds up to 5 beats, not 6.", rest_only=False)}


def test_a_count_that_is_not_whole_is_written_as_a_decimal(tmp_path):
    halves = "<divisions>2</divisions><time><beats>4</beats><beat-type>4</beat-type></time>"
    full = "".join(xml_note("C", 5, 2) for _ in range(4))
    short = xml_note("C", 5, 2) * 2 + xml_note("C", 5, 1)
    assert check(tmp_path, [full, short, full], halves)["2"].message == "Bar 2 adds up to 2.5 beats, not 4."


def test_a_broken_time_signature_is_ignored(tmp_path):
    zero = "<divisions>1</divisions><time><beats>0</beats><beat-type>4</beat-type></time>"
    assert check(tmp_path, [FULL, THREE, FULL], zero) == {}


# --- the hints ---

def bars(marked=(), mild=()):
    found = {n: UnevenBar(f"Bar {n} …", rest_only=False) for n in marked}
    found.update({n: UnevenBar(f"Bar {n} …", rest_only=True) for n in mild})
    return found


def test_no_hint_without_uneven_bars():
    assert bar_hints({}) == []


def test_hint_for_one_marked_bar():
    assert bar_hints(bars(["6"])) == [
        "Bar 6 does not add up to its time signature: a note or a rest is probably missing or misread "
        "there. " + MARK]


def test_hint_for_several_marked_bars():
    assert bar_hints(bars(["5", "6", "12"])) == [
        "3 bars do not add up to their time signature (bars 5, 6 and 12): notes or rests are probably "
        "missing or misread there. " + MARK]


def test_a_long_list_of_bars_is_cut_short():
    hint = bar_hints(bars([str(n) for n in range(1, 16)]))[0]
    assert hint.startswith("15 bars do not add up to their time signature "
                           "(bars 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12 and 3 more):")


def test_hints_for_bars_where_only_a_rest_is_missing():
    assert bar_hints(bars(mild=["8"])) == [
        "In bar 8 a voice stops early where the other one rests. Probably only a rest was not read, "
        "and the tab is right; a note missing at the end of that voice would look the same."]
    assert bar_hints(bars(mild=["8", "16"]))[0].startswith("In bars 8 and 16 a voice stops early")


def test_the_marked_bars_come_before_the_mild_ones():
    hints = bar_hints(bars(marked=["6"], mild=["8", "16"]))
    assert len(hints) == 2 and hints[0].startswith("Bar 6 does not add up") and hints[1].startswith("In bars 8")


# --- the score view ---

PIECE = [FULL,
         THREE + BACK.format(3) + bass(("E", 3, 2), ("A", 3, 2)),         # bar 2: a note is missing
         THREE + xml_rest(1) + BACK.format(4) + bass(("E", 3, 2), ("E", 3, 1)),  # bar 3: only a rest
         FULL]


@pytest.fixture
def piece(tmp_path):
    path = tmp_path / "piece.musicxml"
    path.write_text(xml_score(PIECE, FOUR_FOUR), encoding="utf-8")
    return path


def test_view_marks_every_column_of_an_uneven_bar(piece):
    inst = PRESETS["guitar"]
    score = read_score(piece, default_octave_shift=inst.written_octave_shift)
    found = uneven_bars(read_notation(piece))
    v = build_score_view(score, solve(score, inst), inst, {}, uneven_bars=found)
    by_bar = {}
    for m in v["moments"]:
        by_bar.setdefault(m["measure"], set()).add(m["bar_check"])
    assert by_bar == {"1": {None}, "2": {"Bar 2: a voice adds up to 3 beats, not 4."}, "3": {None}, "4": {None}}
    assert v["hints"] == bar_hints(found) and len(v["hints"]) == 2


def test_view_without_a_bar_check_says_nothing(piece):
    inst = PRESETS["guitar"]
    score = read_score(piece, default_octave_shift=inst.written_octave_shift)
    for nothing in (None, {}):
        v = build_score_view(score, solve(score, inst), inst, {}, uneven_bars=nothing)
        assert v["hints"] == [] and all(m["bar_check"] is None for m in v["moments"])


# --- the session: scans only ---

def scanned(piece):
    """A session whose (fake) homr "reads" ``piece`` out of any picture."""
    code = f"import shutil, sys; shutil.copyfile({str(piece)!r}, sys.argv[1])"
    return Session(settings=Settings(homr_path=sys.executable, scan_engine="homr"),
                   scan_homr_command=lambda exe, src: [sys.executable, "-c", code,
                                                       str(Path(src).with_suffix(".musicxml"))])


def marks(view):
    return sorted({(m["measure"], m["bar_check"]) for m in view["score"]["moments"] if m["bar_check"]})


def test_a_scan_shows_its_uneven_bars(piece):
    s = scanned(piece)
    try:
        s.open_bytes("photo.jpg", b"x")
        s.wait_for_scan(30)
        v = s.view()
        assert v["document"]["kind"] == "scan" and v["scan"]["state"] == "idle"
        assert marks(v) == [("2", "Bar 2: a voice adds up to 3 beats, not 4.")]
        assert [h.split(" ", 2)[:2] for h in v["score"]["hints"]] == [["Bar", "2"], ["In", "bar"]]
        # Still there on the next view (not a one-time notice), and after the instrument changes.
        assert marks(s.view()) == marks(v)
        assert marks(s.set_instrument({"capo": 2})) == marks(v)
        # The view says the same whether or not the page shows the sheet music.
        assert marks(s.set_display({"show_notation": False})) == marks(v)
        assert marks(s.set_display({"show_notation": True})) == marks(v)
    finally:
        s.close()


def test_a_music_file_is_not_checked(piece):
    s = Session()
    try:
        v = s.open_path(piece)
        assert v["document"]["kind"] == "musicxml"
        assert marks(v) == [] and v["score"]["hints"] == []
    finally:
        s.close()


def test_the_sample_piece_adds_up():
    study = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
    assert uneven_bars(read_notation(study)) == {}
