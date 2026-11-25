"""Opt-in: scan a real page with the real Audiveris. Run with ``python -m pytest -m realscan -v``."""

from pathlib import Path

import pytest

from tabapp.scan import find_audiveris
from tabapp.session import Session

PAGE = Path(__file__).parents[1] / "fixtures" / "scan_page.png"


@pytest.mark.realscan
@pytest.mark.skipif(find_audiveris() is None, reason="Audiveris is not installed")
def test_real_scan_of_a_page():
    s = Session()
    try:
        v = s.open_path(PAGE)
        assert v["scan"]["state"] == "running"
        s.wait_for_scan(180)
        v = s.view()
        assert v["scan"] == {"state": "idle", "message": "", "file": ""}
        assert v["document"]["kind"] == "scan" and v["document"]["name"] == "scan_page.png"
        stats = v["score"]["stats"]
        assert stats["notes"] == 8 and stats["placed"] == 8
        names = [n["name"] for m in v["score"]["moments"] for n in m["notes"]]
        # Written C5 D5 E5 F5 | G4 A4 B4 C5; guitar sounds an octave lower.
        assert names == ["C4", "D4", "E4", "F4", "G3", "A3", "B3", "C4"]
        assert s.original_path().read_bytes() == PAGE.read_bytes()
    finally:
        s.close()
