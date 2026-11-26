import json
from fractions import Fraction
from pathlib import Path

import pytest
from helpers import note, seq
from tabsolver.instrument import PRESETS, custom
from tabsolver.musicxml import read_score
from tabsolver.score import Score
from tabsolver.solver import Flag, Solution, solve

from tabapp.viewmodel import build_score_view, format_beat

G = PRESETS["guitar"]
STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
RANGE_HINT = ("Most notes are outside this instrument's range. "
              "Try another Octave setting or a different instrument.")
VIEW_KEYS = {"string_labels", "moments", "flags", "stats", "hints"}
NOTE_KEYS = {"id", "name", "duration", "grace", "placed", "string", "fret", "finger",
             "pinned", "alternatives"}


def view_of(score, inst=G, pins=None):
    pins = pins or {}
    return build_score_view(score, solve(score, inst, pins=pins or None), inst, pins)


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
    assert set(v["moments"][0]) == {"index", "measure", "beat", "onset", "flag", "flag_titles", "notes"}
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
                             "alternatives": []}
    # The brief asserted v["flags"][0]; the real solver also reports a close call on note 0
    # (moment 0), which comes first, so the unplayable flag is the first of its kind.
    flag = next(f for f in v["flags"] if f["kind"] == "unplayable")
    assert flag["moment"] == 1 and flag["beat"] == "2" and v["stats"]["unplayable"] == 1
    assert v["stats"]["unplaced"] == 1 and v["stats"]["released"] == 0
    assert flag == {"kind": "unplayable", "reason": "out_of_range", "title": "Out of range",
                    "measure": "1", "beat": "2", "note_ids": [1],
                    "message": "E is outside the range of guitar", "moment": 1}


def test_close_call_marks_moment():
    v = view_of(seq(64))
    assert v["moments"][0]["flag"] == "close_call"
    assert v["stats"]["close_calls"] == 1
    assert v["flags"][0]["title"] == "Close call" and v["flags"][0]["moment"] == 0


def test_unplayable_wins_over_close_call():
    # The study's last moment has both a held-note flag and a close call on note 14.
    score = read_score(STUDY, default_octave_shift=-1)
    v = view_of(score)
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
    assert v["stats"]["unplayable"] == 1 and v["stats"]["close_calls"] == 1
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
    # The study's last moment has a held-note flag and a close call: both titles, in flag order.
    score = read_score(STUDY, default_octave_shift=-1)
    v = view_of(score)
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
