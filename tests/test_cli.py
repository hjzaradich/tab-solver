import xml.etree.ElementTree as ET
from pathlib import Path
import pytest
from tabsolver.cli import main

STUDY = Path(__file__).parent / "fixtures" / "study.musicxml"

def test_end_to_end(tmp_path, capsys):
    out = tmp_path / "study.tab.musicxml"
    assert main([str(STUDY), "-o", str(out)]) == 0
    text = capsys.readouterr().out
    assert "bar 4, beat 3: cannot be played: F would have to be let go to play B" in text
    assert f"Wrote {out}" in text
    pitched = [x for x in ET.parse(out).getroot().iter("note") if x.find("pitch") is not None]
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
    first = next(x for x in ET.parse(out).getroot().iter("note") if x.find("pitch") is not None)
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
