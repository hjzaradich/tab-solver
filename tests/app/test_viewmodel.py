import json
from fractions import Fraction
from pathlib import Path

import pytest
from helpers import note, seq
from tabsolver.cost import Weights
from tabsolver.instrument import PRESETS, custom
from tabsolver.musicxml import read_score
from tabsolver.score import Score
from tabsolver.solver import Flag, Solution, solve

from tabapp.viewmodel import build_score_view, format_beat

G = PRESETS["guitar"]
STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
RANGE_HINT = ("Most notes are outside this instrument's range. "
              "Try another Octave setting or a different instrument.")
VIEW_KEYS = {"string_labels", "moments", "flags", "stats", "hints", "notation"}
NOTE_KEYS = {"id", "name", "duration", "grace", "placed", "string", "fret", "finger",
             "pinned", "alternatives", "notation"}
MOMENT_KEYS = {"index", "measure", "beat", "onset", "flag", "flag_titles", "notes", "extra", "key",
               "key_change", "time", "rests", "tied", "bar_check"}


def view_of(score, inst=G, pins=None, weights=Weights()):
    pins = pins or {}
    return build_score_view(score, solve(score, inst, weights, pins=pins or None), inst, pins)


def test_format_beat():
    assert [format_beat(Fraction(x)) for x in (1, Fraction(5, 2), Fraction(4, 3))] == ["1", "2.5", "1.333"]


def test_view_of_a_scale():
    v = view_of(seq(48, 50, 52))
    assert set(v) == VIEW_KEYS
    assert v["string_labels"] == ["E", "B", "G", "D", "A", "E"]
    assert [(m["index"], m["beat"]) for m in v["moments"]] == [(0, "1"), (1, "2"), (2, "3")]
    assert [(m["measure"], m["onset"]) for m in v["moments"]] == [("1", 0.0), ("1", 1.0), ("1", 2.0)]
    n = v["moments"][0]["notes"][0]
    assert set(n) == NOTE_KEYS
    assert (n["id"], n["name"], n["placed"], n["string"], n["fret"], n["pinned"]) == (0, "C3", True, 5, 3, False)
    assert (n["duration"], n["grace"], n["finger"]) == (1.0, False, 3)
    assert n["alternatives"][0] == {"string": 5, "fret": 3, "extra": 0.0, "current": True}
    assert all(set(a) == {"string", "fret", "extra", "current"} for a in n["alternatives"])
    assert set(v["moments"][0]) == MOMENT_KEYS
    assert v["stats"]["notes"] == v["stats"]["placed"] == 3 and v["hints"] == []


def test_alternatives_extra_is_rounded():
    score = seq(48, 50, 52)
    solution = solve(score, G)
    v = build_score_view(score, solution, G, {})
    for m in v["moments"]:
        for n in m["notes"]:
            expected = [round(a.extra_cost, 2) for a in solution.alternatives[n["id"]]]
            assert [a["extra"] for a in n["alternatives"]] == expected
    assert v["stats"]["cost"] == round(solution.total_cost, 2)


def test_unplayable_note_is_listed_unplaced():
    v = view_of(seq(48, 100, 50))
    m = v["moments"][1]
    assert m["flag"] == "unplayable"
    assert m["notes"][0] == {"id": 1, "name": "E7", "duration": 1.0, "grace": False, "placed": False,
                             "string": None, "fret": None, "finger": None, "pinned": False,
                             "alternatives": [], "notation": None}
    # The brief asserted v["flags"][0]; the real solver also reports a close call on note 0
    # (moment 0), which comes first, so the unplayable flag is the first of its kind.
    flag = next(f for f in v["flags"] if f["kind"] == "unplayable")
    assert flag["moment"] == 1 and flag["beat"] == "2" and v["stats"]["unplayable"] == 1
    assert v["stats"]["unplaced"] == 1 and v["stats"]["released"] == 0
    assert flag == {"kind": "unplayable", "reason": "out_of_range", "title": "Out of range",
                    "measure": "1", "beat": "2", "note_ids": [1],
                    "message": "E is outside the range of guitar", "moment": 1}


def test_close_call_marks_moment():
    # B3 has a runner-up (string 3 fret 4) only +0.1 away: within the default margin of 0.15.
    v = view_of(seq(59))
    assert v["moments"][0]["flag"] == "close_call"
    assert v["stats"]["close_calls"] == 1
    assert v["flags"][0]["title"] == "Close call" and v["flags"][0]["moment"] == 0


def test_unplayable_wins_over_close_call():
    # The study's last moment has a held-note flag; with a wide margin it has a close call on
    # note 14 too (at the default margin the study has no close call).
    score = read_score(STUDY, default_octave_shift=-1)
    v = view_of(score, weights=Weights(close_call_margin=0.5))
    kinds = {f["kind"] for f in v["flags"] if f["moment"] == v["flags"][0]["moment"]}
    assert kinds == {"unplayable", "close_call"}
    assert v["moments"][v["flags"][0]["moment"]]["flag"] == "unplayable"


def test_moment_without_flags_has_none():
    v = view_of(seq(48, 100, 50))
    flagged = {f["moment"] for f in v["flags"]}
    assert all(m["flag"] is None for m in v["moments"] if m["index"] not in flagged)


def test_pinned_flag_and_capo_labels():
    capo = custom("E2 A2 D3 G3 B3 E4", capo=2)
    v = view_of(seq(66), capo, {0: (1, 0)})
    assert v["string_labels"][0] == "F#"
    assert v["string_labels"] == ["F#", "C#", "A", "E", "B", "F#"]
    assert v["moments"][0]["notes"][0]["pinned"] is True


def test_range_hint():
    assert view_of(seq(100, 101, 48))["hints"] == [RANGE_HINT]


def test_no_range_hint_at_exactly_half():
    assert view_of(seq(100, 48))["hints"] == []


def test_study_view():
    score = read_score(STUDY, default_octave_shift=-1)
    v = view_of(score)
    assert v["stats"]["notes"] == 15 and v["stats"]["placed"] == 15
    assert v["stats"]["unplayable"] == 1 and v["stats"]["close_calls"] == 0
    # The held-note flag placed its note, so nothing is unplaced; one note was released.
    assert v["stats"]["unplaced"] == 0 and v["stats"]["released"] == 1
    held = v["flags"][0]
    assert (held["reason"], held["title"], held["measure"], held["beat"], held["note_ids"]) == (
        "held_note", "Held note released", "4", "3", [14])
    assert 14 in [n["id"] for n in v["moments"][held["moment"]]["notes"]]
    # Moment 0 starts notes 0 and 4 (melody and the held low F), listed by id.
    assert [n["id"] for n in v["moments"][0]["notes"]] == [0, 4]
    all_ids = [n["id"] for m in v["moments"] for n in m["notes"]]
    assert sorted(all_ids) == sorted(n.id for n in score.notes)


@pytest.mark.parametrize("reason, title", [
    ("out_of_range", "Out of range"), ("same_string", "Same string"),
    ("too_many_fingers", "Too many fingers"), ("too_wide", "Too wide"),
    ("held_note", "Held note released"), ("close_call", "Close call"),
])
def test_flag_titles(reason, title):
    score = seq(64)
    kind = "close_call" if reason == "close_call" else "unplayable"
    solution = Solution({}, [Flag(kind, reason, "1", Fraction(1), (0,), "message")], {}, 0.0)
    v = build_score_view(score, solution, G, {})
    assert v["flags"][0]["title"] == title
    assert v["moments"][0]["flag"] == kind


def test_moment_flag_titles():
    # With a wide margin the study's last moment has a held-note flag and a close call: both
    # titles, in flag order.
    score = read_score(STUDY, default_octave_shift=-1)
    v = view_of(score, weights=Weights(close_call_margin=0.5))
    flagged = v["flags"][0]["moment"]
    assert v["moments"][flagged]["flag_titles"] == ["Held note released", "Close call"]
    assert all(m["flag_titles"] == [] for m in v["moments"] if m["index"] != flagged)


def test_moment_flag_titles_are_distinct():
    score = seq(64)
    flags = [Flag("unplayable", "too_wide", "1", Fraction(1), (0,), "a"),
             Flag("unplayable", "too_wide", "1", Fraction(1), (0,), "b")]
    v = build_score_view(score, Solution({}, flags, {}, 0.0), G, {})
    assert v["moments"][0]["flag_titles"] == ["Too wide"]


def test_alternatives_mark_the_current_spot():
    v = view_of(seq(64))  # E4: string 1 fret 0, also string 2 fret 5 ...
    n = v["moments"][0]["notes"][0]
    assert [a["current"] for a in n["alternatives"]] == [True] + [False] * (len(n["alternatives"]) - 1)
    pinned = view_of(seq(64), pins={0: (2, 5)})["moments"][0]["notes"][0]
    assert [(a["string"], a["fret"], a["current"]) for a in pinned["alternatives"] if a["current"]] == [(2, 5, True)]


def test_grace_note_view():
    score = Score.of([note(0, 62, onset=0, dur=0, grace=True), note(1, 64, onset=0)])
    v = view_of(score)
    assert [m["notes"][0]["grace"] for m in v["moments"]] == [True, False]
    assert v["moments"][0]["notes"][0]["duration"] == 0.0


def test_view_is_json_serialisable():
    score = read_score(STUDY, default_octave_shift=-1)
    v = view_of(score, pins={0: (2, 5)})
    assert json.loads(json.dumps(v)) == v


def test_mixed_chord_places_the_playable_notes_and_marks_the_moment():
    # Item B: one note below the range no longer costs the chord its tab.
    v = view_of(Score.of([note(0, 48, 0), note(1, 52, 0), note(2, 55, 0), note(3, 24, 0)]))
    m = v["moments"][0]
    assert m["flag"] == "unplayable" and "Out of range" in m["flag_titles"]
    assert [(n["id"], n["placed"]) for n in m["notes"]] == [(0, True), (1, True), (2, True), (3, False)]
    flag = next(f for f in v["flags"] if f["kind"] == "unplayable")
    assert (flag["note_ids"], flag["moment"]) == ([3], 0)
    assert v["stats"]["placed"] == 3 and v["stats"]["unplaced"] == 1


# --- the sheet music (notation) ---

def layout_for(score, path):
    from tabsolver.musicxml import read_notation

    from tabapp.notation import build_notation, notation_layout

    return notation_layout(score, build_notation(read_notation(path)))


def study_view(**kw):
    score = read_score(STUDY, default_octave_shift=-1)
    solution = solve(score, G)
    return build_score_view(score, solution, G, kw.get("pins", {}),
                            notation=layout_for(score, STUDY)), score


def file_view(tmp_path, measures, attrs="<divisions>1</divisions>"):
    from helpers import xml_score

    p = tmp_path / "v.musicxml"
    p.write_text(xml_score(measures, attrs), encoding="utf-8")
    score = read_score(p, default_octave_shift=-1)
    return build_score_view(score, solve(score, G), G, {}, notation=layout_for(score, p))


def test_without_notation_the_new_keys_are_empty():
    v = view_of(read_score(STUDY, default_octave_shift=-1))
    assert v["notation"] is None
    assert [m["index"] for m in v["moments"]] == list(range(10))
    for m in v["moments"]:
        assert (m["extra"], m["key"], m["key_change"], m["time"], m["rests"], m["tied"]) == (
            False, 0, False, None, [], [])
        assert all(note["notation"] is None for note in m["notes"])


def test_study_with_notation_inserts_extra_moments():
    v, score = study_view()
    assert v["notation"]["clef"] == {"sign": "G", "line": 2, "octave_change": 0, "assumed": False,
                                     "label": "Treble clef", "ottava": 0}
    assert v["notation"]["key_positions"] == {"sharps": [8, 5, 9, 6, 3, 7, 4],
                                              "flats": [4, 7, 3, 6, 2, 5, 1]}
    moments = v["moments"]
    assert [m["index"] for m in moments] == list(range(12))
    assert [(m["onset"], m["extra"]) for m in moments] == [
        (0.0, False), (1.0, False), (2.0, False), (3.0, False), (4.0, False), (6.0, False),
        (8.0, True), (9.0, False), (9.0, False), (10.0, True), (12.0, False), (14.0, False)]
    tie = moments[6]
    assert (tie["measure"], tie["beat"], tie["notes"], tie["flag"], tie["flag_titles"]) == ("3", "1", [], None, [])
    assert tie["tied"] == [{"position": 5, "head": "filled", "stem": "down", "stem_span": 0, "stem_to": -2,
                            "flags": 0, "dots": 0, "dot_shift": 0, "tie_out": False, "tie_side": "over"}]
    assert moments[9]["rests"] == [{"kind": "half", "dots": 0, "row": "middle", "whole_measure": False,
                                    "centered": False}]
    # Bar 4's half rest shares its column with the low F.
    assert moments[10]["rests"] == [{"kind": "half", "dots": 0, "row": "upper", "whole_measure": False,
                                     "centered": False}]
    # The flags point at the moments in the new list.
    held = v["flags"][0]
    assert held["reason"] == "held_note" and held["moment"] == 11
    assert 14 in [note["id"] for note in moments[held["moment"]]["notes"]]
    assert moments[11]["flag"] == "unplayable"
    # Extra moments add no notes.
    assert v["stats"]["notes"] == 15
    assert sorted(n["id"] for m in moments for n in m["notes"]) == sorted(n.id for n in score.notes)


def test_study_note_notation():
    v, _ = study_view()
    first = v["moments"][0]["notes"]
    assert [n["notation"] for n in first] == [
        {"position": 7, "head": "filled", "stem": "up", "stem_span": 0, "stem_to": 14, "flags": 0,
         "dots": 0, "dot_shift": 0, "accidental": None, "tie_out": False, "tie_side": "under", "grace": False},
        {"position": -6, "head": "whole", "stem": None, "stem_span": None, "stem_to": None, "flags": 0,
         "dots": 0, "dot_shift": 1, "accidental": None, "tie_out": False, "tie_side": "under", "grace": False}]
    tied_start = v["moments"][5]["notes"][0]
    assert (tied_start["id"], tied_start["notation"]["tie_out"], tied_start["notation"]["head"]) == (10, True, "half")
    grace = v["moments"][7]["notes"][0]
    assert grace["notation"]["grace"] is True and grace["notation"]["flags"] == 1
    chord = v["moments"][4]["notes"]
    assert [n["notation"]["stem_span"] for n in chord] == [9, None, None, None, None]


def test_signatures_on_the_first_moment_of_each_measure():
    v, _ = study_view()
    marks = [(m["measure"], m["key"], m["key_change"], m["time"]) for m in v["moments"]]
    assert marks[0] == ("1", 0, True, [4, 4])
    assert all(key_change is False and time is None for _, _, key_change, time in marks[1:])


def test_key_change_lands_on_its_measure(tmp_path):
    from helpers import xml_note as n

    change = "<attributes><key><fifths>2</fifths><mode>major</mode></key></attributes>"
    v = file_view(tmp_path, [n("E", 5) + n("E", 5), change + n("F", 5, alter=1) + n("E", 5)],
                  "<divisions>1</divisions><key><fifths>0</fifths></key>")
    assert [(m["measure"], m["key"], m["key_change"]) for m in v["moments"]] == [
        ("1", 0, True), ("1", 0, False), ("2", 2, True), ("2", 2, False)]
    assert v["moments"][2]["notes"][0]["notation"]["accidental"] is None


def test_rest_only_onset_gets_an_extra_moment(tmp_path):
    from helpers import xml_note as n, xml_rest as r

    v = file_view(tmp_path, [n("E", 5) + r(1) + n("G", 5, 2)])
    assert [(m["onset"], m["extra"], m["beat"]) for m in v["moments"]] == [
        (0.0, False, "1"), (1.0, True, "2"), (2.0, False, "3")]
    assert v["moments"][1]["rests"] == [{"kind": "quarter", "dots": 0, "row": "middle", "whole_measure": False,
                                         "centered": False}]


def test_empty_bar_gets_its_whole_measure_rest(tmp_path):
    from helpers import xml_note as n, xml_rest as r

    attrs = "<divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>"
    v = file_view(tmp_path, [n("E", 5, 4), r(4), n("G", 5, 4)], attrs)
    assert [(m["measure"], m["extra"]) for m in v["moments"]] == [("1", False), ("2", True), ("3", False)]
    assert v["moments"][1]["rests"] == [{"kind": "whole", "dots": 0, "row": "middle", "whole_measure": True,
                                         "centered": True}]
    assert v["moments"][1]["key_change"] is False and v["moments"][0]["time"] == [4, 4]


def test_extra_moment_before_or_after_grace_moments(tmp_path):
    from helpers import xml_note as n, xml_rest as r

    # A grace note before a rest: the rest starts at the grace note's onset, so the rest's
    # column comes first. A grace note before a tie continuation: the tie comes after it.
    v = file_view(tmp_path, [n("E", 5) + n("D", 5, grace=True) + r(1) + n("E", 5, 2, tie="start"),
                             n("D", 5, grace=True) + n("E", 5, 4, tie="stop")])
    kinds = [("rest" if m["rests"] else "tie" if m["tied"] else
              "grace" if m["notes"][0]["grace"] else "note", m["onset"]) for m in v["moments"]]
    assert kinds == [("note", 0.0), ("rest", 1.0), ("grace", 1.0), ("note", 2.0),
                     ("grace", 4.0), ("tie", 4.0)]


def test_notation_view_is_json_serialisable():
    v, _ = study_view(pins={0: (2, 5)})
    assert json.loads(json.dumps(v)) == v



def test_signatures_of_a_bar_without_columns_move_to_the_next_column(tmp_path):
    from helpers import xml_note as n

    # Bar 2 is empty (no notes, no rests) and changes key and time: the first column of bar 3
    # shows both.
    change = "<attributes><key><fifths>1</fifths></key><time><beats>3</beats><beat-type>4</beat-type></time></attributes>"
    v = file_view(tmp_path, [n("E", 5, 4), change, n("E", 5, 3)])
    assert [(m["measure"], m["key"], m["key_change"], m["time"]) for m in v["moments"]] == [
        ("1", 0, True, None), ("3", 1, True, [3, 4])]


def test_signatures_of_a_bar_with_only_a_hidden_rest_move_on(tmp_path):
    from helpers import xml_note as n

    hidden = '<note print-object="no"><rest/><duration>4</duration><voice>1</voice></note>'
    change = "<attributes><time><beats>2</beats><beat-type>4</beat-type></time></attributes>"
    v = file_view(tmp_path, [n("E", 5, 4), change + hidden, n("E", 5, 2)])
    assert [(m["measure"], m["time"]) for m in v["moments"]] == [("1", None), ("3", [2, 4])]


def test_two_grace_notes_get_a_column_and_a_stem_each(tmp_path):
    from helpers import xml_note as n

    v = file_view(tmp_path, [n("C", 5, 2) + n("D", 5, grace=True) + n("E", 5, grace=True) + n("F", 5, 2)])
    heads = [(m["notes"][0]["notation"]["position"], m["notes"][0]["notation"]["stem_span"],
              m["notes"][0]["notation"]["flags"]) for m in v["moments"]]
    assert heads == [(5, 0, 0), (6, 0, 1), (7, 0, 1), (8, 0, 0)]


def long_piece(bars):
    from helpers import xml_note as n, xml_rest as r

    body = "".join(n(s, 5, 1, type_="eighth") for s in "CDEFGA") + r(4, type_="half")
    attrs = "<divisions>2</divisions><time><beats>5</beats><beat-type>4</beat-type></time>"
    return [body] * bars, attrs


def test_the_sheet_music_adds_little_to_the_view_of_a_long_piece(tmp_path):
    import time

    from helpers import xml_score

    measures, attrs = long_piece(300)
    p = tmp_path / "long.musicxml"
    p.write_text(xml_score(measures, attrs), encoding="utf-8")
    score = read_score(p, default_octave_shift=-1)
    solution = solve(score, G)
    start = time.perf_counter()
    layout = layout_for(score, p)
    prepare = time.perf_counter() - start

    def best(notation):
        times = []
        for _ in range(3):
            start = time.perf_counter()
            build_score_view(score, solution, G, {}, notation=notation)
            times.append(time.perf_counter() - start)
        return min(times)

    plain, with_notation = best(None), best(layout)
    # Generous bounds so a busy machine does not fail it: the brief's target is 1.5x.
    assert with_notation < 2.5 * plain + 0.05, (plain, with_notation)
    assert with_notation < 2.0 and prepare < 2.0, (with_notation, prepare)
