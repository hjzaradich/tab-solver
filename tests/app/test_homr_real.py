"""Opt-in: scan a real page with the real homr. Run with ``python -m pytest -m realhomr -v``."""

from pathlib import Path

import pytest

from tabapp import scan
from tabapp.session import Session
from tabapp.settings import Settings

PAGE = Path(__file__).parents[1] / "fixtures" / "scan_page.png"


@pytest.mark.realhomr
@pytest.mark.skipif(scan.find_homr() is None, reason="homr is not installed")
def test_real_homr_scan_of_a_page():
    # The safety net in conftest.py hides an installed homr from every session; this test wants it.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("tabapp.session.find_homr", scan.find_homr)
        _scan_the_page()


def _scan_the_page():
    s = Session(Settings(scan_engine="homr"))
    try:
        v = s.open_path(PAGE)
        assert v["scan"]["state"] == "running"
        s.wait_for_scan(300)
        v = s.view()
        assert v["scan"] == {"state": "idle", "message": "", "file": ""}
        assert v["document"]["kind"] == "scan" and v["document"]["name"] == "scan_page.png"
        assert v["notices"] == []
        stats = v["score"]["stats"]
        assert stats["notes"] == 8 and stats["placed"] == 8
        names = [n["name"] for m in v["score"]["moments"] for n in m["notes"]]
        # Written C5 D5 E5 F5 | G4 A4 B4 C5; guitar sounds an octave lower.
        assert names == ["C4", "D4", "E4", "F4", "G3", "A3", "B3", "C4"]
        assert all(m["bar_check"] is None for m in v["score"]["moments"]) and v["score"]["hints"] == []
        assert s.original_path().read_bytes() == PAGE.read_bytes()
    finally:
        s.close()
