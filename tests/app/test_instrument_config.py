from dataclasses import replace

import pytest

from tabapp.instrument_config import InstrumentConfig, preset_list
from tabsolver.instrument import PRESETS


def test_default_is_standard_guitar():
    inst = InstrumentConfig().build()
    assert inst.open_strings == PRESETS["guitar"].open_strings
    assert inst.written_octave_shift == -1


def test_from_preset_copies_numbers():
    c = InstrumentConfig.from_preset("bass-5")
    assert (c.frets, c.open_reach, c.barre_reach) == (20, 4, 3)
    assert c.tuning_text() == "B0 E1 A1 D2 G2"


def test_overrides_apply_to_preset():
    inst = replace(InstrumentConfig(), capo=2, open_reach=6).build()
    assert (inst.capo, inst.open_reach) == (2, 6)


def test_custom_tuning():
    c = InstrumentConfig(preset=None, tuning="G4  C4 E4 A4", frets=12)
    assert c.build().open_strings == (69, 64, 60, 67)
    assert c.tuning_text() == "G4 C4 E4 A4"


def test_dict_round_trip():
    c = InstrumentConfig(preset=None, tuning="D2 A2 D3 G3 B3 E4", capo=3, octave_shift=-1)
    assert InstrumentConfig.from_dict(c.to_dict()) == c


@pytest.mark.parametrize(
    "bad",
    [{"frets": "19"}, {"capo": True}, {"preset": 3}, {"octave_shift": 9},
     {"octave_shift": "auto"}, {"tuning": 5}],
)
def test_from_dict_rejects(bad):
    with pytest.raises(ValueError):
        InstrumentConfig.from_dict(bad)


def test_from_dict_ignores_unknown_keys():
    assert InstrumentConfig.from_dict({"nope": 1}) == InstrumentConfig()


def test_bad_values_fail_at_build():
    with pytest.raises(ValueError):
        InstrumentConfig(capo=19).build()
    with pytest.raises(ValueError):
        InstrumentConfig(preset=None, tuning="H2").build()


def test_unknown_preset():
    with pytest.raises(ValueError, match="Unknown instrument: lute"):
        InstrumentConfig.from_preset("lute")


def test_preset_list():
    items = preset_list()
    assert [i["id"] for i in items] == list(PRESETS)
    assert items[0] == {
        "id": "guitar", "name": "guitar", "label": "Guitar", "tuning": "E2 A2 D3 G3 B3 E4",
        "frets": 19, "open_reach": 5, "barre_reach": 4,
    }


def test_preset_labels_are_for_people():
    labels = {i["id"]: i["label"] for i in preset_list()}
    assert labels == {"guitar": "Guitar", "guitar-drop-d": "Guitar, drop D",
                      "guitar-7": "7-string guitar", "bass-4": "Bass, 4 strings",
                      "bass-5": "Bass, 5 strings"}


def test_preset_label_falls_back_to_name(monkeypatch):
    import tabapp.instrument_config as ic
    monkeypatch.setitem(ic.PRESETS, "lute", PRESETS["guitar"])
    assert preset_list()[-1]["label"] == "guitar"


def test_custom_tuning_is_read_like_a_guitar():
    # Item A: written an octave above where it sounds, like the presets.
    inst = InstrumentConfig(preset=None, tuning="E2 A2 D3 G3 B3 E4").build()
    assert inst.written_octave_shift == PRESETS["guitar"].written_octave_shift == -1
