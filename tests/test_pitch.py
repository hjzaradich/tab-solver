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
