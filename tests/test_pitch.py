import pytest
from tabsolver.pitch import parse_pitch, pitch_name, pitch_letter

def test_parse_pitch():
    assert parse_pitch("C4") == 60
    assert parse_pitch("E2") == 40
    assert parse_pitch("F#3") == 54
    assert parse_pitch("Bb1") == 34
    assert parse_pitch("B0") == 23

def test_pitch_name_uses_sharps():
    assert pitch_name(40) == "E2"
    assert pitch_name(54) == "F#3"
    assert pitch_letter(54) == "F#"

@pytest.mark.parametrize("bad", ["", "H2", "C", "4C", "C#b4"])
def test_parse_pitch_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_pitch(bad)


# --- final fix wave, item D: lower-case note letters ---

@pytest.mark.parametrize("text, midi", [
    ("e2", 40), ("a2", 45), ("f#3", 54), ("bb1", 34), ("Bb1", 34), ("b1", 35), ("c4", 60),
])
def test_parse_pitch_accepts_lower_case_letters(text, midi):
    assert parse_pitch(text) == midi

@pytest.mark.parametrize("bad", ["h2", "e", "e2 ", "eB2", "e##2", "E2b"])
def test_parse_pitch_still_rejects_bad_lower_case(bad):
    with pytest.raises(ValueError):
        parse_pitch(bad)
