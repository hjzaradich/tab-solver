"""``tabapp.musescore``: finding MuseScore, its command lines, converting and launching (with a fake)."""

import subprocess
import sys
import textwrap
import time
import zipfile
from pathlib import Path

import pytest

from tabapp.musescore import (MUSESCORE_URL, MuseScoreError, convert, convert_command, find_musescore,
                              launch, open_command)

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"
FAKE = [sys.executable, str(Path(__file__).with_name("fake_musescore.py"))]


def fake_convert(src, dst):
    return [*FAKE, "-o", str(dst), str(src)]


def python(code):
    return [sys.executable, "-c", textwrap.dedent(code)]


@pytest.fixture
def no_install(tmp_path, monkeypatch):
    """No MuseScore anywhere: every place find_musescore looks is an empty folder."""
    for var in ("ProgramFiles", "LOCALAPPDATA"):
        d = tmp_path / "env" / var
        d.mkdir(parents=True)
        monkeypatch.setenv(var, str(d))
    monkeypatch.setenv("MUSESCORE_EXE", str(tmp_path / "env" / "missing" / "MuseScore4.exe"))
    monkeypatch.setenv("PATH", "")
    monkeypatch.chdir(tmp_path / "env")  # on Windows shutil.which also looks in the current folder


def make_exe(folder, name="MuseScore4.exe"):
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / name
    exe.write_text("", encoding="utf-8")
    return exe


# --- constants and commands ---

def test_constants_and_command_shapes():
    assert MUSESCORE_URL == "https://musescore.org/download"
    assert convert_command(Path("M.exe"), Path("in.musicxml"), Path("out.mscz")) == [
        "M.exe", "-o", "out.mscz", "in.musicxml"]
    assert open_command(Path("M.exe"), Path("a b.mscz")) == ["M.exe", "a b.mscz"]


# --- finding MuseScore ---

def test_find_prefers_configured_then_env(tmp_path, no_install, monkeypatch):
    configured = make_exe(tmp_path / "mine")
    env_exe = make_exe(tmp_path / "env-exe")
    make_exe(tmp_path / "env" / "ProgramFiles" / "MuseScore 4" / "bin")
    monkeypatch.setenv("MUSESCORE_EXE", str(env_exe))
    assert find_musescore(str(configured)) == configured
    assert find_musescore() == env_exe
    assert find_musescore("") == env_exe


def test_find_install_folders_in_order(tmp_path, no_install):
    pf = tmp_path / "env" / "ProgramFiles"
    local = make_exe(tmp_path / "env" / "LOCALAPPDATA" / "Programs" / "MuseScore 4" / "bin")
    v3 = make_exe(pf / "MuseScore 3" / "bin", "MuseScore3.exe")
    studio = make_exe(pf / "MuseScore Studio 4" / "bin")
    v4 = make_exe(pf / "MuseScore 4" / "bin")
    for expected in (v4, studio, v3, local):
        assert find_musescore() == expected
        expected.unlink()
    assert find_musescore() is None


@pytest.mark.parametrize("name", ["MuseScore4", "MuseScore3", "mscore"])
def test_find_on_path(tmp_path, no_install, monkeypatch, name):
    exe = make_exe(tmp_path / "bin", name + (".exe" if sys.platform == "win32" else ""))
    if sys.platform != "win32":
        exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_musescore() == exe


@pytest.mark.skipif(sys.platform != "win32", reason="PATHEXT is Windows-only")
@pytest.mark.parametrize("suffix", [".cmd", ".bat", ".com"])
def test_find_on_path_needs_an_exe(tmp_path, no_install, monkeypatch, suffix):
    # A script next to the app (the current folder is searched too) must never be run.
    make_exe(tmp_path / "env", "MuseScore4" + suffix)
    make_exe(tmp_path / "bin", "mscore" + suffix)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_musescore() is None


def test_find_skips_unset_variables_and_missing_files(tmp_path, no_install, monkeypatch):
    for var in ("MUSESCORE_EXE", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    assert find_musescore() is None
    assert find_musescore(str(tmp_path / "nope.exe")) is None
    assert find_musescore(str(tmp_path)) is None  # a folder is not a program


# --- converting ---

def test_convert_success_both_ways(tmp_path):
    mscz, back = tmp_path / "a.mscz", tmp_path / "back.musicxml"
    convert(fake_convert(STUDY, mscz), mscz)
    assert zipfile.is_zipfile(mscz)
    convert(fake_convert(mscz, back), back)
    assert back.read_bytes() == STUDY.read_bytes()


def test_convert_passes_the_process_to_on_start(tmp_path):
    seen = []
    convert(fake_convert(STUDY, tmp_path / "a.mscz"), tmp_path / "a.mscz", on_start=seen.append)
    assert len(seen) == 1 and isinstance(seen[0], subprocess.Popen) and seen[0].returncode == 0


@pytest.mark.parametrize("stem", ["fail", "empty"])
def test_convert_failure(tmp_path, stem):
    dst = tmp_path / f"{stem}.mscz"
    with pytest.raises(MuseScoreError) as e:
        convert(fake_convert(STUDY, dst), dst)
    assert str(e.value) == "MuseScore could not convert the piece."


def test_convert_exit_0_without_output_fails(tmp_path):
    with pytest.raises(MuseScoreError, match="could not convert"):
        convert(python("pass"), tmp_path / "never.mscz")


def test_convert_does_not_accept_a_leftover_file(tmp_path):
    dst = tmp_path / "old.mscz"
    dst.write_bytes(b"from before")
    with pytest.raises(MuseScoreError, match="could not convert"):
        convert(python("pass"), dst)


def test_convert_cannot_start(tmp_path):
    with pytest.raises(MuseScoreError) as e:
        convert([str(tmp_path / "nope.exe"), "-o", "x", "y"], tmp_path / "x")
    assert str(e.value).startswith("MuseScore could not be started: ")
    assert "[WinError" not in str(e.value)


def pid_running(pid):
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return str(pid) in out.split()
    import os
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_convert_timeout_kills_the_process_tree(tmp_path):
    pid_file = tmp_path / "child.pid"
    code = f"""
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        open({str(pid_file)!r}, "w").write(str(child.pid))
        time.sleep(30)
        """
    start = time.monotonic()
    with pytest.raises(MuseScoreError) as e:
        convert(python(code), tmp_path / "x.mscz", timeout=3)
    assert str(e.value) == "MuseScore took too long and was stopped."
    assert time.monotonic() - start < 15
    assert not pid_running(int(pid_file.read_text()))


def test_convert_slow_fake_times_out(tmp_path):
    dst = tmp_path / "slow.mscz"
    start = time.monotonic()
    with pytest.raises(MuseScoreError, match="took too long"):
        convert(fake_convert(STUDY, dst), dst, timeout=1)
    assert time.monotonic() - start < 10 and not dst.exists()


# --- launching the window ---

def test_launch_returns_the_id_of_a_live_process(tmp_path):
    import warnings

    from tabapp import musescore

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no ResourceWarning: the process object is kept
        pid = launch([*FAKE, str(tmp_path / "x.mscz")])
        import gc
        gc.collect()
    assert isinstance(pid, int)
    time.sleep(0.3)
    (proc,) = [p for p in musescore._LAUNCHED if p.pid == pid]
    assert proc.poll() is None  # the "window" keeps running; launch did not wait for it
    # (conftest kills it after the test)


def test_launch_forgets_finished_windows(tmp_path):
    from tabapp import musescore

    first = launch([sys.executable, "-c", "pass"])
    deadline = time.monotonic() + 10
    while any(p.pid == first and p.poll() is None for p in musescore._LAUNCHED):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    second = launch([*FAKE, str(tmp_path / "x.mscz")])
    assert [p.pid for p in musescore._LAUNCHED] == [second]


def test_launch_cannot_start(tmp_path):
    with pytest.raises(MuseScoreError) as e:
        launch([str(tmp_path / "nope.exe"), "x.mscz"])
    assert str(e.value).startswith("MuseScore could not be started: ")
