"""Opt-in: a round trip through the real MuseScore. Run with ``python -m pytest -m realmusescore -v``.

Only the headless converter runs; MuseScore's window is never opened.
"""

from pathlib import Path

import pytest

from tabapp.musescore import convert, convert_command, find_musescore
from tabsolver.musicxml import read_score

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"


@pytest.mark.realmusescore
@pytest.mark.skipif(find_musescore() is None, reason="MuseScore is not installed")
def test_real_round_trip_keeps_every_pitch(tmp_path):
    exe = find_musescore()
    mscz, back = tmp_path / "study.mscz", tmp_path / "back.musicxml"
    convert(convert_command(exe, STUDY, mscz), mscz)
    convert(convert_command(exe, mscz, back), back)
    before = [n.pitch for n in read_score(STUDY).notes]
    after = [n.pitch for n in read_score(back).notes]
    assert len(before) == 15 and after == before
