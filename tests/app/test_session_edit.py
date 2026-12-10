"""``Session.edit`` / ``undo`` / ``redo``: corrections to the open piece, with history."""

import json
import logging
from pathlib import Path

import pytest
from helpers import TWO_PART_SCORE, xml_note, xml_score, xml_tab

from tabapp.session import Session, SessionError

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
# Study note ids: 0 E5, 1 G5, 2 A5, 3 G5, 4 F3 | 5-9 the chord C4 E4 G4 C5 E5, 10 C5 (tied
# into bar 3) | 12 D5 grace, 13 E5 | 14 B5, 15 F3. Guitar music sounds an octave lower.


@pytest.fixture
def session():
    s = Session()
    s.open_path(STUDY)
    yield s
    s.close()


def note(v, note_id):
    for m in v["score"]["moments"]:
        for x in m["notes"]:
            if x["id"] == note_id:
                return x
    return None


def names(v):
    return {x["id"]: x["name"] for m in v["score"]["moments"] for x in m["notes"]}


def state(v):
    """A view without what an undo is allowed to change: timing, revision, history, notices."""
    v = json.loads(json.dumps(v))
    for key in ("notices", "edits", "focus_note"):
        v.pop(key)
    v["document"].pop("revision")
    v["score"]["stats"].pop("solve_ms")
    return v


def source(s):
    return (s._work_dir / "source.musicxml").read_bytes()


def spare_spot(v, note_id):
    """A spot the note could take that is not the current one."""
    return next((a["string"], a["fret"]) for a in note(v, note_id)["alternatives"] if not a["current"])


# --- each correction ---

def test_key(session):
    v = session.edit({"op": "key", "fifths": 3})
    assert v["score"]["notation"]["key"] == 3
    assert names(v)[1] == "G#4" and names(v)[5] == "C#3"
    assert v["edits"] == {"count": 1, "can_undo": True, "can_redo": False, "locked": False, "locked_reason": None}
    assert v["focus_note"] is None
    assert v["document"]["revision"] == 2


def test_clef(session):
    v = session.edit({"op": "clef", "clef": "treble8"})
    assert v["score"]["notation"]["clef_choice"] == "treble8"
    # Positions stay, so the written notes drop an octave; with Octave on Auto a treble-8 clef
    # means "sounds as written", so the guitar plays the same notes as before.
    assert names(v)[0] == "E4"
    assert note(v, 0)["notation"]["position"] == 7
    v = session.edit({"op": "clef", "clef": "bass"})
    assert v["score"]["notation"]["clef_choice"] == "bass"
    assert v["score"]["notation"]["clef"]["label"] == "Bass clef"
    assert note(v, 0)["notation"]["position"] == 7


def test_clef_with_octave_as_written_moves_the_tab_an_octave(session):
    v = session.set_instrument({"octave_shift": 0})
    assert names(v)[0] == "E5"
    v = session.edit({"op": "clef", "clef": "treble8"})
    assert names(v)[0] == "E4"


def test_move(session):
    v = session.edit({"op": "move", "note_id": 0, "steps": 1})
    assert names(v)[0] == "F4" and note(v, 0)["notation"]["position"] == 8
    assert v["focus_note"] == 0
    v = session.edit({"op": "move", "note_id": 0, "steps": -7})
    assert names(v)[0] == "F3"
    v = session.edit({"op": "move", "note_id": 10, "steps": 7})
    assert names(v)[10] == "C5" and note(v, 10)["duration"] == 3.0


def test_accidental(session):
    v = session.edit({"op": "accidental", "note_id": 1, "accidental": "sharp"})
    assert names(v)[1] == "G#4" and note(v, 1)["notation"]["accidental"] == "sharp"
    assert v["focus_note"] == 1
    v = session.edit({"op": "accidental", "note_id": 1, "accidental": None})
    assert names(v)[1] == "G4" and note(v, 1)["notation"]["accidental"] is None


def test_delete_the_grace_note_and_undo(session):
    v = session.edit({"op": "delete", "note_id": 12})
    assert v["score"]["stats"]["notes"] == 14 and v["focus_note"] == 12  # the E5 after it
    v = session.undo()
    assert v["score"]["stats"]["notes"] == 15 and v["focus_note"] is None
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": True, "locked": False, "locked_reason": None}


def test_delete_a_lone_note_leaves_a_rest(session):
    v = session.edit({"op": "delete", "note_id": 2})
    assert v["score"]["stats"]["notes"] == 14 and note(v, 2)["name"] == "G4"  # the old 3
    assert any(r["kind"] == "quarter" for m in v["score"]["moments"] for r in m["rests"])


def test_add(session):
    v = session.edit({"op": "add", "note_id": 0, "direction": "above"})
    assert v["focus_note"] == 1 and names(v)[1] == "G4" and names(v)[2] == "G4"
    assert v["score"]["stats"]["notes"] == 16
    v = session.edit({"op": "add", "note_id": 0, "direction": "below"})
    assert v["focus_note"] == 1 and names(v)[1] == "C4"


def test_engine_refusals_are_shown_as_they_are(session):
    with pytest.raises(SessionError, match="^A note cannot be added to a grace note.$"):
        session.edit({"op": "add", "note_id": 12, "direction": "above"})
    with pytest.raises(SessionError, match="^That chord already has this note.$"):
        session.edit({"op": "add", "note_id": 5, "direction": "above"})


# --- refusals ---

def test_no_document():
    s = Session()
    try:
        with pytest.raises(SessionError, match="^Open a piece first.$"):
            s.edit({"op": "key", "fifths": 1})
        assert s.undo()["document"] is None
        v = s.redo()
        assert v["document"] is None and v["edits"] == {"count": 0, "can_undo": False, "can_redo": False, "locked": False, "locked_reason": None}
        assert v["focus_note"] is None
    finally:
        s.close()


@pytest.mark.parametrize("data", [
    [], "key", {}, {"op": "x"}, {"op": "key"}, {"op": "key", "fifths": 8}, {"op": "key", "fifths": "3"},
    {"op": "key", "fifths": True}, {"op": "key", "fifths": 1.0}, {"op": "clef", "clef": "alto"},
    {"op": "clef"}, {"op": "move", "note_id": 0, "steps": 2}, {"op": "move", "note_id": "0", "steps": 1},
    {"op": "move", "note_id": 0}, {"op": "accidental", "note_id": 0},
    {"op": "accidental", "note_id": 0, "accidental": "double-sharp"},
    {"op": "add", "note_id": 0, "direction": "up"}, {"op": "delete", "note_id": 0, "extra": 1},
    {"op": "delete", "note_id": True},
])
def test_malformed_corrections(session, data):
    before = source(session)
    with pytest.raises(SessionError, match="^That correction is not valid.$"):
        session.edit(data)
    assert source(session) == before and session.view()["edits"]["count"] == 0


@pytest.mark.parametrize("note_id", [99, -1, 11])
def test_unknown_note(session, note_id):
    with pytest.raises(SessionError, match="^That note is not in this piece.$"):
        session.edit({"op": "delete", "note_id": note_id})


def test_a_piece_without_notation_cannot_be_corrected(monkeypatch):
    monkeypatch.setattr("tabapp.session._read_notation", lambda reading, part, score: None)
    s = Session()
    try:
        s.open_path(STUDY)
        with pytest.raises(SessionError, match="^This piece cannot be corrected here.$"):
            s.edit({"op": "key", "fifths": 1})
    finally:
        s.close()


# --- all or nothing ---

def test_a_refused_correction_changes_nothing(session):
    session.pin(13, *spare_spot(session.view(), 13))
    before_view, before_source = state(session.view()), source(session)
    with pytest.raises(SessionError):
        session.edit({"op": "add", "note_id": 12, "direction": "above"})
    assert state(session.view()) == before_view and source(session) == before_source
    assert not (session._work_dir / "incoming.musicxml").exists()


def test_a_failing_solve_changes_nothing(session, monkeypatch, caplog):
    session.pin(13, *spare_spot(session.view(), 13))
    before_view, before_source = state(session.view()), source(session)

    def broken(*args):
        raise ValueError("solver broke")
    monkeypatch.setattr("tabapp.session._timed_solve", broken)
    with pytest.raises(SessionError, match="^That correction could not be made"):
        session.edit({"op": "move", "note_id": 0, "steps": 1})
    monkeypatch.undo()
    v = session.view()
    assert state(v) == before_view and source(session) == before_source
    assert v["edits"]["count"] == 0
    assert not (session._work_dir / "incoming.musicxml").exists()


# --- pins ---

def test_pins_follow_their_notes(session):
    spot = spare_spot(session.view(), 13)
    session.pin(13, *spot)
    v = session.edit({"op": "delete", "note_id": 12})
    assert v["pins"] == {"12": list(spot)} and note(v, 12)["pinned"]
    v = session.edit({"op": "add", "note_id": 0, "direction": "above"})
    assert v["pins"] == {"13": list(spot)}
    assert v["notices"] == []


def test_the_pin_of_a_deleted_note_goes_quietly(session):
    session.pin(13, *spare_spot(session.view(), 13))
    v = session.edit({"op": "delete", "note_id": 13})
    assert v["pins"] == {}
    assert "Removed 1 pin that no longer fits." not in v["notices"]


def test_the_pin_of_a_moved_note_no_longer_fits(session):
    session.pin(13, *spare_spot(session.view(), 13))
    v = session.edit({"op": "move", "note_id": 13, "steps": 1})
    assert v["pins"] == {} and "Removed 1 pin that no longer fits." in v["notices"]


# --- a tab staff that an edit makes a plain copy of the notes ---

_FOLDED = "This change made the tab staff a copy of the notes, so each note is now read once."
_FOLDED_PINS = _FOLDED + " The pins were cleared, because they no longer pointed at the same notes."


def tab_staff_piece(tmp_path):
    """Notation E F G A on staff 1; a TAB staff below with E F G B, so it is not folded on opening.

    Ids as opened: 0-3 the notation, 4-7 the tab staff (7 is its B).
    """
    attrs = ('<divisions>1</divisions><staves>2</staves>'
             '<clef number="1"><sign>G</sign><line>2</line></clef>'
             '<clef number="2"><sign>TAB</sign><line>5</line></clef>')
    upper = "".join(xml_note(s, 4, staff=1) for s in "EFGA")
    lower = "".join(xml_tab(xml_note(s, 4, staff=2, voice=5), 2, f) for s, f in zip("EFGB", (5, 6, 8, 12)))
    path = tmp_path / "tab_staff_edit.musicxml"
    path.write_text(xml_score([upper + "<backup><duration>4</duration></backup>" + lower], attributes=attrs),
                    encoding="utf-8")
    return path


def count(v):
    return sum(len(m["notes"]) for m in v["score"]["moments"])


def test_an_edit_that_makes_the_tab_staff_a_copy_folds_it_and_clears_the_pins(session, tmp_path):
    v = session.open_path(tab_staff_piece(tmp_path))
    assert count(v) == 8
    spot = spare_spot(v, 0)
    session.pin(0, *spot)
    v = session.edit({"op": "move", "note_id": 7, "steps": -1})
    assert count(v) == 4 and v["pins"] == {} and _FOLDED_PINS in v["notices"]
    assert v["focus_note"] is None and v["focus_only"] is False
    dst = tmp_path / "folded_edit.tabproj"
    session.export_to("project", dst)
    other = Session()
    try:
        reopened = other.open_path(dst)
        assert count(reopened) == 4 and reopened["notices"] == []
    finally:
        other.close()
    v = session.undo()
    assert count(v) == 8 and v["pins"] == {"0": list(spot)}
    v = session.redo()
    assert count(v) == 4 and v["pins"] == {}


def test_such_an_edit_without_pins_says_only_that_the_tab_staff_was_folded(session, tmp_path):
    session.open_path(tab_staff_piece(tmp_path))
    v = session.edit({"op": "move", "note_id": 7, "steps": -1})
    assert count(v) == 4 and _FOLDED in v["notices"] and _FOLDED_PINS not in v["notices"]


def test_an_edit_that_leaves_the_tab_staff_different_keeps_the_pins(session, tmp_path):
    v = session.open_path(tab_staff_piece(tmp_path))
    spot = spare_spot(v, 0)
    session.pin(0, *spot)
    v = session.edit({"op": "move", "note_id": 1, "steps": 1})
    assert count(v) == 8 and v["pins"] == {"0": list(spot)}
    assert _FOLDED not in v["notices"] and _FOLDED_PINS not in v["notices"]


# --- history ---

def test_undo_and_redo_restore_exactly(session):
    session.pin(13, *spare_spot(session.view(), 13))
    start, start_source = state(session.view()), source(session)
    edits = [{"op": "key", "fifths": -2}, {"op": "move", "note_id": 0, "steps": 1},
             {"op": "accidental", "note_id": 1, "accidental": "flat"}, {"op": "delete", "note_id": 12},
             {"op": "add", "note_id": 13, "direction": "below"}, {"op": "clef", "clef": "bass"}]
    after = []
    for data in edits:
        session.edit(data)
        after.append((state(session.view()), source(session)))
    for i in range(len(edits) - 1, -1, -1):
        v = session.undo()
        expected = (start, start_source) if i == 0 else after[i - 1]
        assert (state(v), source(session)) == expected, i
    assert session.view()["edits"] == {"count": 0, "can_undo": False, "can_redo": True, "locked": False, "locked_reason": None}
    for i in range(len(edits)):
        v = session.redo()
        assert (state(v), source(session)) == after[i], i
    assert v["edits"] == {"count": len(edits), "can_undo": True, "can_redo": False, "locked": False, "locked_reason": None}


def test_nothing_to_undo_or_redo_returns_the_view_unchanged(session):
    before = state(session.view())
    assert state(session.undo()) == before and state(session.redo()) == before
    assert session.view()["document"]["revision"] == 1


def test_a_new_correction_clears_redo(session):
    session.edit({"op": "key", "fifths": 1})
    session.undo()
    v = session.edit({"op": "key", "fifths": 2})
    assert v["edits"] == {"count": 1, "can_undo": True, "can_redo": False, "locked": False, "locked_reason": None}


def test_history_holds_at_most_50(session):
    for i in range(51):
        v = session.edit({"op": "key", "fifths": (i + 1) % 2})
    assert v["edits"]["count"] == 50
    for _ in range(50):
        v = session.undo()
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": True, "locked": False, "locked_reason": None}
    assert v["score"]["notation"]["key"] == 1  # the state before the first correction is out of reach


@pytest.mark.parametrize("data", [
    {"op": "key", "fifths": 0}, {"op": "clef", "clef": "treble"},
    {"op": "accidental", "note_id": 0, "accidental": None},
])
def test_a_correction_that_changes_nothing_adds_no_history(session, data):
    before, before_source = state(session.view()), source(session)
    v = session.edit(data)
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": False, "locked": False, "locked_reason": None}
    assert state(v) == before and source(session) == before_source
    assert v["document"]["revision"] == 1
    assert not (session._work_dir / "incoming.musicxml").exists()


def test_an_unexpected_engine_error_changes_nothing(session, monkeypatch, caplog):
    before, before_source = state(session.view()), source(session)

    def broken(self, src, dst, part):
        dst.write_text("half", encoding="utf-8")
        raise RuntimeError("engine bug")
    monkeypatch.setattr("tabapp.corrections.Correction.apply", broken)
    with caplog.at_level(logging.ERROR, logger="tabapp"):
        with pytest.raises(SessionError, match="^That correction could not be made.$"):
            session.edit({"op": "move", "note_id": 0, "steps": 1})
    assert "engine bug" in caplog.text
    assert state(session.view()) == before and source(session) == before_source
    assert session.view()["edits"]["count"] == 0
    assert not (session._work_dir / "incoming.musicxml").exists()


def test_opening_clears_history(session):
    session.edit({"op": "key", "fifths": 1})
    session.undo()
    session.edit({"op": "key", "fifths": 1})
    v = session.open_path(STUDY)
    assert v["edits"] == {"count": 0, "can_undo": False, "can_redo": False, "locked": False, "locked_reason": None}


def test_changing_part_clears_history(session, tmp_path):
    p = tmp_path / "duet.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("E", 5), p2=xml_note("E", 3)), encoding="utf-8")
    session.open_path(p)
    session.edit({"op": "move", "note_id": 0, "steps": 1})
    v = session.set_instrument({"part": 1})
    assert v["edits"]["count"] == 0
    assert session.set_instrument({"capo": 1})["edits"]["count"] == 0


def test_instrument_change_keeps_history(session):
    session.edit({"op": "key", "fifths": 1})
    assert session.set_instrument({"capo": 2})["edits"]["count"] == 1
    v = session.undo()
    assert v["instrument"]["capo"] == 2 and v["score"]["notation"]["key"] == 0


# --- what the page is told ---

def test_focus_note_is_one_shot(session):
    assert session.view()["focus_note"] is None
    assert session.edit({"op": "move", "note_id": 13, "steps": -1})["focus_note"] == 13
    assert session.view()["focus_note"] is None
    assert session.edit({"op": "delete", "note_id": 0})["focus_note"] == 3  # the F3 under it
    assert session.edit({"op": "move", "note_id": 12, "steps": 1})["focus_note"] == 12
    assert session.undo()["focus_note"] is None
    assert session.redo()["focus_note"] is None


def test_hint_when_the_sheet_music_is_hidden_once_per_document(session):
    hint = 'Turn on "Show sheet music" to see what you are correcting.'
    assert hint in session.edit({"op": "key", "fifths": 1})["notices"]
    assert hint not in session.edit({"op": "key", "fifths": 2})["notices"]
    session.open_path(STUDY)
    assert hint in session.edit({"op": "key", "fifths": 1})["notices"]
    session.open_path(STUDY)
    session.set_display({"show_notation": True})
    assert hint not in session.edit({"op": "key", "fifths": 1})["notices"]


def test_notation_choices(session):
    notation = session.view()["score"]["notation"]
    assert notation["key"] == 0 and notation["clef_choice"] == "treble"
    assert notation["clef_choices"] == [
        {"id": "treble", "label": "Treble"},
        {"id": "treble8", "label": "Treble, sounding an octave lower (guitar)"},
        {"id": "bass", "label": "Bass"}]
    labels = {c["fifths"]: c["label"] for c in notation["key_choices"]}
    assert [c["fifths"] for c in notation["key_choices"]] == list(range(-7, 8))
    assert labels[0] == "No sharps or flats (C major / A minor)"
    assert labels[1] == "1 sharp (G major / E minor)"
    assert labels[3] == "3 sharps (A major / F♯ minor)"
    assert labels[-2] == "2 flats (B♭ major / G minor)"
    assert labels[-7] == "7 flats (C♭ major / A♭ minor)"
    assert labels[7] == "7 sharps (C♯ major / A♯ minor)"


def test_clef_choice_is_other_for_any_other_clef(tmp_path):
    p = tmp_path / "alto.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("C", 4), p2="").replace(
        "<sign>G</sign><line>2</line>", "<sign>C</sign><line>3</line>", 1), encoding="utf-8")
    none = tmp_path / "none.musicxml"
    none.write_text(TWO_PART_SCORE.format(p1=xml_note("C", 4), p2="").replace(
        "<clef><sign>G</sign><line>2</line></clef>", "", 1), encoding="utf-8")
    s = Session()
    try:
        assert s.open_path(p)["score"]["notation"]["clef_choice"] == "other"
        assert s.open_path(none)["score"]["notation"]["clef_choice"] == "other"
        v = s.edit({"op": "clef", "clef": "treble"})
        assert v["score"]["notation"]["clef_choice"] == "treble"
    finally:
        s.close()


def test_each_correction_is_logged(session, caplog):
    with caplog.at_level(logging.INFO, logger="tabapp"):
        session.edit({"op": "move", "note_id": 12, "steps": 1})
        session.edit({"op": "key", "fifths": -1})
        session.undo()
        session.redo()
    lines = [r.getMessage() for r in caplog.records]
    assert "corrected: move note 12 by 1" in lines and "corrected: key -1" in lines
    assert "undid a correction" in lines and "redid a correction" in lines


CHANGED = "^The piece changed. Try again.$"


@pytest.mark.parametrize("command", [
    lambda s, r: s.edit({"op": "move", "note_id": 0, "steps": 1}, revision=r),
    lambda s, r: s.undo(revision=r), lambda s, r: s.redo(revision=r),
    lambda s, r: s.pin(0, 2, 5, revision=r), lambda s, r: s.unpin(0, revision=r),
    lambda s, r: s.clear_pins(revision=r),
])
def test_a_command_for_another_revision_is_refused(session, command):
    session.edit({"op": "key", "fifths": 1})
    session.undo()
    session.pin(0, 2, 5)
    revision = session.view()["document"]["revision"]
    before, before_source = state(session.view()), source(session)
    for stale in (revision - 1, revision + 1, str(revision), True):
        with pytest.raises(SessionError, match=CHANGED):
            command(session, stale)
    assert state(session.view()) == before and source(session) == before_source
    command(session, revision)  # the right one is accepted


def test_document_id_changes_only_when_another_piece_opens(session, tmp_path):
    v = session.view()
    assert v["document"]["id"] == 1
    v = session.edit({"op": "key", "fifths": 1})
    assert (v["document"]["id"], v["document"]["revision"]) == (1, 2)
    v = session.undo()
    assert (v["document"]["id"], v["document"]["revision"]) == (1, 3)
    assert session.open_path(STUDY)["document"]["id"] == 2
    name, data = session.export("project")
    (tmp_path / name).write_bytes(data)
    assert session.open_path(tmp_path / name)["document"]["id"] == 3


@pytest.mark.parametrize("deleted, focus", [
    (6, 6),     # E4 of the chord C4 E4 G4 C5 E5: the nearest in its column, G4 (was 7)
    (2, 2),     # A5 alone in its column: the next column's first note, G5 (was 3)
    (12, 12),   # the grace note: the next column, E5 (was 13)
    (14, None),  # the last note: nothing after it, focus goes to the tab
])
def test_after_a_delete_focus_goes_to_a_neighbour(session, deleted, focus):
    v = session.edit({"op": "delete", "note_id": deleted})
    assert v["focus_note"] == focus and v["focus_only"] is (focus is not None)
    assert session.view()["focus_only"] is False
    if focus is not None:
        old = {6: 7, 2: 3, 12: 13}[deleted]
        assert note(v, focus)["name"] == names(session.undo())[old]


def test_focus_only_is_false_after_other_corrections(session):
    assert session.view()["focus_only"] is False
    assert session.edit({"op": "move", "note_id": 0, "steps": 1})["focus_only"] is False


def test_when_two_notes_join_the_lower_ids_pin_wins(tmp_path):
    p = tmp_path / "broken-tie.musicxml"
    p.write_text(TWO_PART_SCORE.format(
        p1=xml_note("C", 5, 2, tie="start") + xml_note("D", 5, 2, tie="stop") + xml_note("E", 5), p2=""),
        encoding="utf-8")
    s = Session()
    try:
        v = s.open_path(p)
        first = spare_spot(v, 0)
        s.pin(0, *first)
        s.pin(1, *spare_spot(s.view(), 1))
        v = s.edit({"op": "move", "note_id": 1, "steps": -1})
        assert v["pins"] == {"0": list(first)}
    finally:
        s.close()


CLEF_HINT = ('With Octave on Auto, "Treble" and "Treble, sounding an octave lower (guitar)" give the same tab; '
             "the choice only changes how the music is drawn.")


def test_clef_hint_only_when_auto_reads_treble_an_octave_down(session):
    assert session.view()["score"]["notation"]["clef_hint"] == CLEF_HINT
    assert session.set_instrument({"octave_shift": 0})["score"]["notation"]["clef_hint"] is None
    assert session.set_instrument({"octave_shift": None})["score"]["notation"]["clef_hint"] == CLEF_HINT
    v = session.set_instrument({"preset": None, "tuning": "C4 E4 G4", "octave_shift": None})
    assert v["score"]["notation"]["clef_hint"] == CLEF_HINT  # a custom tuning reads like a guitar


def test_no_clef_hint_on_a_file_that_declares_its_octave(tmp_path):
    # WHY: an export says its octave with a <transpose>; there the clef change moves the tab.
    s = Session()
    try:
        assert s.open_sample()["score"]["notation"]["clef_hint"] == CLEF_HINT
        exported = tmp_path / "sample_export.musicxml"
        exported.write_bytes(s.export("musicxml")[1])
        assert s.open_path(exported)["score"]["notation"]["clef_hint"] is None
    finally:
        s.close()


def test_project_keeps_the_corrections(session, tmp_path):
    session.edit({"op": "accidental", "note_id": 1, "accidental": "sharp"})
    name, data = session.export("project")
    p = tmp_path / name
    p.write_bytes(data)
    other = Session()
    try:
        v = other.open_path(p)
        assert names(v)[1] == "G#4" and v["edits"]["count"] == 0
    finally:
        other.close()


# --- polish round ---

def test_a_correction_that_changes_nothing_keeps_the_note_selected(session):
    v = session.edit({"op": "accidental", "note_id": 1, "accidental": None})
    assert v["focus_note"] == 1 and v["focus_only"] is False
    assert v["edits"]["count"] == 0 and v["document"]["revision"] == 1
    assert session.edit({"op": "key", "fifths": 0})["focus_note"] is None


def test_a_part_change_invalidates_commands_for_the_old_part(tmp_path):
    p = tmp_path / "duet.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("E", 5) + xml_note("G", 5), p2=xml_note("E", 3) + xml_note("A", 3)),
                 encoding="utf-8")
    s = Session()
    try:
        v = s.open_path(p)
        old_revision, old_id = v["document"]["revision"], v["document"]["id"]
        v = s.set_instrument({"part": 1})
        assert v["document"]["revision"] > old_revision and v["document"]["id"] > old_id
        before = state(s.view())
        with pytest.raises(SessionError, match=CHANGED):
            s.pin(0, 6, 0, revision=old_revision)  # the revision is checked before the spot
        with pytest.raises(SessionError, match=CHANGED):
            s.edit({"op": "move", "note_id": 0, "steps": 1}, revision=old_revision)
        assert state(s.view()) == before
        # Other instrument changes keep both.
        v2 = s.set_instrument({"capo": 1})
        assert (v2["document"]["revision"], v2["document"]["id"]) == (v["document"]["revision"], v["document"]["id"])
    finally:
        s.close()


KEY_CHANGES = "This piece had key changes. It now has one key signature throughout; Undo brings them back."
CLEF_CHANGES = "This piece had clef changes. It now has one clef throughout; Undo brings them back."


def test_flattening_key_or_clef_changes_says_so(tmp_path):
    change = ("<attributes><key><fifths>2</fifths></key>"
              "<clef><sign>F</sign><line>4</line></clef></attributes>")
    p = tmp_path / "changes.musicxml"
    p.write_text(TWO_PART_SCORE.format(p1=xml_note("C", 5, 4) + "</measure><measure number=\"2\">" + change
                                       + xml_note("F", 3, 4, alter=1), p2=""), encoding="utf-8")
    s = Session()
    try:
        s.open_path(p)
        notices = s.edit({"op": "key", "fifths": 1})["notices"]
        assert KEY_CHANGES in notices and CLEF_CHANGES not in notices
        notices = s.edit({"op": "clef", "clef": "treble8"})["notices"]
        assert CLEF_CHANGES in notices and KEY_CHANGES not in notices
    finally:
        s.close()


def test_an_ordinary_piece_gets_no_such_notice(session):
    for data in ({"op": "key", "fifths": 2}, {"op": "clef", "clef": "bass"}):
        notices = session.edit(data)["notices"]
        assert KEY_CHANGES not in notices and CLEF_CHANGES not in notices
