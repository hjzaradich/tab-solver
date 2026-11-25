import json

import pytest

from tabapp.instrument_config import InstrumentConfig
from tabapp.project import PROJECT_SUFFIX, ProjectData, load_project, save_project


def good(**changes):
    doc = {"format": "tabsolver-project", "version": 1, "name": "a.musicxml",
           "musicxml": "<score-partwise/>", "instrument": InstrumentConfig().to_dict(),
           "part": 0, "pins": {"3": [2, 5]}}
    doc.update(changes)
    return doc


def write(tmp_path, doc):
    p = tmp_path / "x.tabproj"
    p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return p


def test_suffix():
    assert PROJECT_SUFFIX == ".tabproj"


def test_round_trip(tmp_path):
    p = tmp_path / "p.tabproj"
    data = ProjectData("Canción.musicxml", "<score-partwise/>", InstrumentConfig(capo=2), 1, {3: (2, 5)})
    save_project(p, data)
    assert load_project(p) == data


def test_file_layout(tmp_path):
    p = tmp_path / "p.tabproj"
    save_project(p, ProjectData("Canción.musicxml", "<x/>", InstrumentConfig(), 0, {3: (2, 5)}))
    text = p.read_bytes().decode("utf-8")
    doc = json.loads(text)
    assert list(doc)[:2] == ["format", "version"] and doc["pins"] == {"3": [2, 5]}
    assert doc["instrument"] == InstrumentConfig().to_dict()
    assert text.startswith('{\n "format"')      # indent 1
    assert "Canción" in text                    # not \u-escaped


@pytest.mark.parametrize("text", [
    "nope", "[]", "", '{"format": "other", "version": 1}',
    '{"format": "tabsolver-project", "version": 1}',
])
def test_rejects_non_projects(tmp_path, text):
    with pytest.raises(ValueError, match="not a Tab Solver project"):
        load_project(write(tmp_path, text))


def test_rejects_non_utf8(tmp_path):
    p = tmp_path / "x.tabproj"
    p.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match="not a Tab Solver project"):
        load_project(p)


@pytest.mark.parametrize("key", ["name", "musicxml", "instrument", "part", "pins"])
def test_rejects_missing_key(tmp_path, key):
    doc = good()
    del doc[key]
    with pytest.raises(ValueError, match="not a Tab Solver project"):
        load_project(write(tmp_path, doc))


@pytest.mark.parametrize("changes", [
    {"name": 3}, {"musicxml": None}, {"part": -1}, {"part": "0"}, {"part": True}, {"part": 1.5},
    {"pins": []}, {"pins": {"x": [1, 2]}}, {"pins": {"-1": [1, 2]}}, {"pins": {"1": [1]}},
    {"pins": {"1": [1, "2"]}}, {"pins": {"1": [True, 2]}}, {"pins": {"1": "ab"}},
    {"instrument": []}, {"instrument": {"capo": "two"}}, {"instrument": {"tuning": 5}},
    {"version": "1"}, {"version": 0},
])
def test_rejects_mistyped_values(tmp_path, changes):
    with pytest.raises(ValueError, match="not a Tab Solver project"):
        load_project(write(tmp_path, good(**changes)))


@pytest.mark.parametrize("field", ["musicxml", "name"])
def test_rejects_text_that_cannot_be_utf8(tmp_path, field):
    # A lone surrogate is legal JSON text but cannot be encoded; build the JSON by hand.
    raw = json.dumps(good()).replace(json.dumps(good()[field]), '"\\ud800"', 1)  # JSON escape: backslash, u, d800
    assert "\\ud800" in raw
    with pytest.raises(ValueError, match="not a Tab Solver project"):
        load_project(write(tmp_path, raw))


@pytest.mark.parametrize("pins", [
    {"1" + "0" * 9: [1, 0]}, {"9" * 5000: [1, 0]}, {"1": [1, 1000]}, {"1": [1000, 1]},
    {"1": [-1, 0]}, {"1": [1, -1]},
])
def test_rejects_out_of_range_pins(tmp_path, pins):
    with pytest.raises(ValueError, match="not a Tab Solver project"):
        load_project(write(tmp_path, good(pins=pins)))


def test_accepts_boundary_pins(tmp_path):
    data = load_project(write(tmp_path, good(pins={"999999999": [0, 999], "0": [999, 0]})))
    assert data.pins == {999999999: (0, 999), 0: (999, 0)}


def test_rejects_newer_version(tmp_path):
    with pytest.raises(ValueError, match="newer version"):
        load_project(write(tmp_path, good(version=2)))


def test_newer_version_wins_over_other_problems(tmp_path):
    with pytest.raises(ValueError, match="newer version"):
        load_project(write(tmp_path, {"format": "tabsolver-project", "version": 7}))


def test_missing_file_is_an_oserror(tmp_path):
    with pytest.raises(OSError):
        load_project(tmp_path / "nope.tabproj")
