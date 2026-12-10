import xml.etree.ElementTree as ET
from pathlib import Path
import pytest
from tabsolver.cli import main

STUDY = Path(__file__).parent / "fixtures" / "study.musicxml"

def _tab_staff(path):
    """The pitched notes of the exported tab staff (staff 2), in file order."""
    return [x for x in ET.parse(path).getroot().iter("note")
            if x.find("pitch") is not None and x.findtext("staff") == "2"]

def test_end_to_end(tmp_path, capsys):
    out = tmp_path / "study.tab.musicxml"
    assert main([str(STUDY), "-o", str(out)]) == 0
    text = capsys.readouterr().out
    assert "bar 4, beat 3: cannot be played: F would have to be let go to play B" in text
    assert f"Wrote {out}" in text
    pitched = _tab_staff(out)
    assert len(pitched) == 16
    assert all(x.findtext("notations/technical/fret") is not None for x in pitched)
    assert pitched[4].findtext("notations/technical/string") == "6"   # the held low F
    assert pitched[4].findtext("notations/technical/fret") == "1"

def test_default_output_name(tmp_path):
    src = tmp_path / "piece.musicxml"
    src.write_text(STUDY.read_text())
    assert main([str(src)]) == 0
    assert (tmp_path / "piece.tab.musicxml").exists()

def test_pin_flag(tmp_path, capsys):
    out = tmp_path / "o.musicxml"
    assert main([str(STUDY), "-o", str(out), "--pin", "0:2:5"]) == 0
    first = _tab_staff(out)[0]
    assert (first.findtext("notations/technical/string"), first.findtext("notations/technical/fret")) == ("2", "5")

def test_custom_tuning_and_reach(tmp_path, capsys):
    assert main([str(STUDY), "-o", str(tmp_path / "o.musicxml"),
                 "--tuning", "D2 A2 D3 G3 B3 E4", "--open-reach", "6", "--barre-reach", "5",
                 "--octave-shift", "-1"]) == 0
    assert "D2 A2 D3 G3 B3 E4" in capsys.readouterr().out

def test_errors_return_2(tmp_path, capsys):
    assert main([str(tmp_path / "missing.musicxml")]) == 2
    assert main([str(STUDY), "--pin", "0:1:3"]) == 2
    assert main([str(STUDY), "--instrument", "guitar", "--tuning", "E2 A2"]) == 2
    assert "error:" in capsys.readouterr().err

@pytest.mark.parametrize("name, data", [("garbage.musicxml", b"hello"), ("garbage.mxl", b"not a zip")])
def test_unreadable_file_returns_2(tmp_path, capsys, name, data):
    bad = tmp_path / name
    bad.write_bytes(data)
    assert main([str(bad)]) == 2
    assert "error:" in capsys.readouterr().err


# --- final fix wave, items A and D ---

def _frets(path):
    return [(x.findtext("notations/technical/string"), x.findtext("notations/technical/fret"))
            for x in _tab_staff(path)]

def test_custom_tuning_reads_like_the_guitar_preset(tmp_path, capsys):
    preset, custom = tmp_path / "preset.musicxml", tmp_path / "custom.musicxml"
    assert main([str(STUDY), "-o", str(preset)]) == 0
    assert main([str(STUDY), "-o", str(custom), "--tuning", "e2 a2 d3 g3 b3 e4"]) == 0
    assert _frets(custom) == _frets(preset)
    assert "custom: E2 A2 D3 G3 B3 E4" in capsys.readouterr().out

def test_custom_tuning_with_octave_shift_zero_reads_as_written(tmp_path, capsys):
    out = tmp_path / "o.musicxml"
    assert main([str(STUDY), "-o", str(out), "--tuning", "E2 A2 D3 G3 B3 E4", "--octave-shift", "0"]) == 0
    assert _frets(out) != _frets_of_guitar(tmp_path)

def _frets_of_guitar(tmp_path):
    out = tmp_path / "g.musicxml"
    assert main([str(STUDY), "-o", str(out)]) == 0
    return _frets(out)

def test_tuning_help_says_low_string_first(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert 'low string first, e.g. "E2 A2 D3 G3 B3 E4"' in help_text
    tuning_help = help_text.rsplit("--tuning TUNING", 1)[1].split("--frets", 1)[0]
    assert "octave" in tuning_help
