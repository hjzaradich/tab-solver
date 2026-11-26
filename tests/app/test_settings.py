from tabapp.settings import Settings, data_dir


def test_data_dir_honours_env(tmp_path):
    assert data_dir() == tmp_path / "home" and data_dir().is_dir()


def test_round_trip():
    s = Settings(audiveris_path="C:/x/Audiveris.exe", instrument={"preset": "bass-4"},
                 show_notation=True)
    s.save()
    assert Settings.load() == s
    assert not (data_dir() / "settings.json.tmp").exists()


def test_missing_file_gives_defaults():
    assert Settings.load() == Settings()


def test_corrupt_file_is_set_aside():
    (data_dir() / "settings.json").write_text("{not json", encoding="utf-8")
    assert Settings.load() == Settings()
    assert (data_dir() / "settings.json.bad").exists()
    assert not (data_dir() / "settings.json").exists()


def test_non_object_is_set_aside():
    (data_dir() / "settings.json").write_text("[1, 2]", encoding="utf-8")
    assert Settings.load() == Settings()
    assert (data_dir() / "settings.json.bad").exists()


def test_wrong_types_fall_back():
    (data_dir() / "settings.json").write_text(
        '{"audiveris_path": 5, "instrument": "x", "extra": 1}', encoding="utf-8"
    )
    assert Settings.load() == Settings()


def test_partial_file_keeps_valid_keys():
    (data_dir() / "settings.json").write_text(
        '{"audiveris_path": "a", "instrument": 3}', encoding="utf-8"
    )
    assert Settings.load() == Settings(audiveris_path="a")


def test_show_notation_defaults_off_and_needs_a_bool():
    assert Settings().show_notation is False
    (data_dir() / "settings.json").write_text('{"show_notation": 1}', encoding="utf-8")
    assert Settings.load().show_notation is False
    (data_dir() / "settings.json").write_text('{"show_notation": true}', encoding="utf-8")
    assert Settings.load().show_notation is True


def test_musescore_path_round_trips_and_needs_a_string():
    assert Settings().musescore_path == ""
    s = Settings(musescore_path="C:/x/MuseScore4.exe")
    s.save()
    assert Settings.load().musescore_path == "C:/x/MuseScore4.exe"
    (data_dir() / "settings.json").write_text('{"musescore_path": 5}', encoding="utf-8")
    assert Settings.load().musescore_path == ""
