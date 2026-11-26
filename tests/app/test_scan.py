import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from tabapp.scan import (AUDIVERIS_URL, SCAN_SUFFIXES, ScanError, audiveris_command, find_audiveris,
                         kill_tree, progress_message, run_scan)

FAKE = [sys.executable, str(Path(__file__).with_name("fake_audiveris.py"))]

# Real Audiveris 5.11 output lines (see task notes).
STEP_LINE = "INFO  [page]            StepMonitoring 98   | HEADS"
OCR_LINE = "WARN  [page]              TesseractOCR 335  | The collection of supported languages is empty"
EXPORT_LINE = r"INFO  [page]             ScoreExporter 164  | Score page exported to C:\x\out\page.mxl"


def cmd(src, out):
    return [*FAKE, "-output", str(out), "--", str(src)]


def python(code):
    """A scanner command that runs ``code`` in a fresh Python."""
    return [sys.executable, "-c", textwrap.dedent(code)]


@pytest.fixture
def no_install(tmp_path, monkeypatch):
    """No Audiveris anywhere: every place find_audiveris looks is an empty folder."""
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        d = tmp_path / "env" / var
        d.mkdir(parents=True)
        monkeypatch.setenv(var, str(d))
    monkeypatch.setenv("AUDIVERIS_EXE", str(tmp_path / "env" / "missing" / "Audiveris.exe"))
    monkeypatch.setenv("PATH", "")
    # On Windows shutil.which also looks in the current folder.
    monkeypatch.chdir(tmp_path / "env")


def make_exe(folder):
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "Audiveris.exe"
    exe.write_text("", encoding="utf-8")
    return exe


# --- Constants and the command ---

def test_constants():
    assert AUDIVERIS_URL == "https://github.com/Audiveris/audiveris/releases/latest"
    assert SCAN_SUFFIXES == (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")


def test_command_shape():
    assert audiveris_command(Path("A.exe"), Path("in.pdf"), Path("out")) == [
        "A.exe", "-batch", "-transcribe", "-export", "-output", "out", "--", "in.pdf"]


# --- Finding Audiveris ---

def test_find_prefers_configured(tmp_path, no_install, monkeypatch):
    exe = make_exe(tmp_path)
    other = make_exe(tmp_path / "env" / "ProgramFiles" / "Audiveris")
    monkeypatch.setenv("AUDIVERIS_EXE", str(other))
    assert find_audiveris(str(exe)) == exe


def test_find_uses_env_then_program_files(tmp_path, no_install, monkeypatch):
    env_exe = make_exe(tmp_path / "custom")
    pf_exe = make_exe(tmp_path / "env" / "ProgramFiles" / "Audiveris")
    monkeypatch.setenv("AUDIVERIS_EXE", str(env_exe))
    assert find_audiveris() == env_exe
    monkeypatch.delenv("AUDIVERIS_EXE")
    assert find_audiveris() == pf_exe


def test_find_later_install_folders(tmp_path, no_install):
    x86 = make_exe(tmp_path / "env" / "ProgramFiles(x86)" / "Audiveris")
    assert find_audiveris() == x86
    x86.unlink()
    local = make_exe(tmp_path / "env" / "LOCALAPPDATA" / "Programs" / "Audiveris")
    assert find_audiveris() == local


def test_find_on_path(tmp_path, no_install, monkeypatch):
    exe = make_exe(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    if sys.platform != "win32":
        exe.chmod(0o755)
        exe.rename(exe.with_suffix(""))
        exe = exe.with_suffix("")
    assert find_audiveris() == exe


def test_find_none(tmp_path, no_install):
    assert find_audiveris() is None
    # A configured path that does not exist, or is a folder, is skipped rather than returned.
    assert find_audiveris(str(tmp_path / "nope" / "Audiveris.exe")) is None
    assert find_audiveris(str(tmp_path)) is None


def test_find_skips_unset_variables(tmp_path, no_install, monkeypatch):
    for var in ("AUDIVERIS_EXE", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    assert find_audiveris() is None
    local = make_exe(tmp_path / "loc" / "Programs" / "Audiveris")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "loc"))
    assert find_audiveris() == local


def test_find_follows_the_file_system(tmp_path, no_install):
    exe = make_exe(tmp_path / "a")
    assert find_audiveris(str(exe)) == exe
    exe.unlink()
    assert find_audiveris(str(exe)) is None


# --- Progress text ---

def test_progress_message_for_sample_lines():
    assert progress_message(STEP_LINE) == "Reading the notes…"
    assert progress_message(OCR_LINE) is None
    assert progress_message(EXPORT_LINE) == "Finishing…"


@pytest.mark.parametrize("step, text", [
    ("LOAD", "Loading the page…"),
    *[(s, "Finding the staves…") for s in ("BINARY", "SCALE", "GRID")],
    ("HEADERS", "Reading clefs and key…"),
    *[(s, "Reading the notes…")
      for s in ("STEM_SEEDS", "BEAMS", "LEDGERS", "HEADS", "STEMS", "REDUCTION", "CUE_BEAMS")],
    ("TEXTS", "Reading text…"),
    *[(s, "Working out the rhythm…") for s in ("MEASURES", "CHORDS", "CURVES", "SYMBOLS", "LINKS", "RHYTHMS")],
    ("PAGE", "Putting the page together…"),
    ("SOMETHING_NEW", "Working…"),
])
def test_progress_message_for_every_step(step, text):
    assert progress_message(f"INFO  [p]       StepMonitoring.java:98   | {step}") == text


def test_progress_message_ignores_other_lines():
    assert progress_message("fake: start") is None
    assert progress_message("") is None


# --- Running ---

def test_run_scan_returns_result_and_streams_output(tmp_path):
    lines = []
    files = run_scan(cmd(tmp_path / "page.pdf", tmp_path / "o"), tmp_path / "o", on_output=lines.append)
    assert [f.name for f in files] == ["page.mxl"]
    assert files[0] == tmp_path / "o" / "page" / "page.mxl"
    assert lines == ["fake: start", "fake: done"]


def test_run_scan_creates_the_output_folder(tmp_path):
    out = tmp_path / "a" / "b"
    run_scan(cmd(tmp_path / "page.pdf", out), out)
    assert out.is_dir()


def test_run_scan_orders_movements(tmp_path):
    files = run_scan(cmd(tmp_path / "two.pdf", tmp_path / "o"), tmp_path / "o")
    assert [f.name for f in files] == ["two.mvt1.mxl", "two.mvt2.mxl"]


def test_run_scan_natural_order_and_suffixes(tmp_path):
    out = tmp_path / "o"
    # Files directly in the folder and in a sub-folder (both Audiveris layouts); other files are ignored.
    code = f"""
        from pathlib import Path
        out = Path({str(out)!r})
        for name in ["mvt10.mxl", "mvt2.mxl", "sub/a.MusicXML", "b.xml", "page.omr", "page.log"]:
            p = out / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        """
    files = run_scan(python(code), out)
    assert [f.relative_to(out).as_posix() for f in files] == ["b.xml", "mvt2.mxl", "mvt10.mxl", "sub/a.MusicXML"]


def test_success_is_judged_by_files_not_exit_code(tmp_path):
    out = tmp_path / "o"
    code = f"""
        import sys
        from pathlib import Path
        Path({str(out)!r}, "page.mxl").write_text("x")
        sys.exit(3)
        """
    assert [f.name for f in run_scan(python(code), out)] == ["page.mxl"]


@pytest.mark.parametrize("stem", ["fail", "empty"])
def test_no_music(tmp_path, stem):
    with pytest.raises(ScanError, match="did not find any music") as e:
        run_scan(cmd(tmp_path / f"{stem}.pdf", tmp_path / "o"), tmp_path / "o")
    assert str(e.value) == "The scanner did not find any music in this file.\nfake: start\nfake: done"


def test_no_music_without_output_has_no_tail(tmp_path):
    with pytest.raises(ScanError) as e:
        run_scan(python("pass"), tmp_path / "o")
    assert str(e.value) == "The scanner did not find any music in this file."


def test_error_tail_is_the_last_20_lines_without_log_columns(tmp_path):
    code = f"""
        for i in range(25):
            print(f"INFO  [page]   Something.java:{{i}}  | line {{i}}")
        print()
        print({OCR_LINE!r})
        """
    with pytest.raises(ScanError) as e:
        run_scan(python(code), tmp_path / "o")
    lines = str(e.value).split("\n")
    assert lines[0] == "The scanner did not find any music in this file."
    assert lines[1:] == [f"line {i}" for i in range(6, 25)] + ["The collection of supported languages is empty"]


def test_output_lines_are_stripped_and_blank_lines_skipped(tmp_path):
    lines = []
    with pytest.raises(ScanError):
        run_scan(python("print('  a  '); print(); print('b')"), tmp_path / "o", on_output=lines.append)
    assert lines == ["a", "b"]


def test_a_failing_output_handler_does_not_stop_the_scan(tmp_path):
    def broken(line):
        raise RuntimeError("handler bug")

    files = run_scan(cmd(tmp_path / "page.pdf", tmp_path / "o"), tmp_path / "o", on_output=broken)
    assert [f.name for f in files] == ["page.mxl"]


def test_on_start_receives_the_running_process(tmp_path):
    seen = []
    run_scan(cmd(tmp_path / "page.pdf", tmp_path / "o"), tmp_path / "o", on_start=seen.append)
    assert len(seen) == 1 and isinstance(seen[0], subprocess.Popen) and seen[0].returncode is not None


def test_timeout(tmp_path):
    start = time.monotonic()
    with pytest.raises(ScanError, match="took too long") as e:
        run_scan(cmd(tmp_path / "slow.pdf", tmp_path / "o"), tmp_path / "o", timeout=1)
    assert str(e.value) == "The scanner took too long and was stopped."
    assert time.monotonic() - start < 10
    assert not list((tmp_path / "o").rglob("*.mxl"))


def test_cannot_start(tmp_path):
    with pytest.raises(ScanError, match="could not be started") as e:
        run_scan([str(tmp_path / "nope.exe")], tmp_path / "o")
    assert str(e.value).startswith("The scanner could not be started: ")
    assert "Error" not in str(e.value) and "[WinError" not in str(e.value)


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


@pytest.mark.skipif(sys.platform != "win32", reason="the process-tree kill is Windows-specific")
def test_timeout_kills_the_whole_process_tree(tmp_path):
    # Like Audiveris.exe starting Java: the scanner starts a child that would outlive it.
    pid_file = tmp_path / "child.pid"
    code = f"""
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        open({str(pid_file)!r}, "w").write(str(child.pid))
        time.sleep(30)
        """
    start = time.monotonic()
    with pytest.raises(ScanError, match="took too long"):
        run_scan(python(code), tmp_path / "o", timeout=3)
    assert time.monotonic() - start < 15
    child = int(pid_file.read_text())
    assert not pid_running(child)


def test_kill_tree_on_a_finished_process_is_harmless():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    kill_tree(proc)
    assert proc.returncode == 0


# --- final fix wave, item G(2): the child never outlives an exception ---

def test_exception_from_on_start_kills_the_scanner(tmp_path):
    seen = []

    def broken(proc):
        seen.append(proc)
        raise RuntimeError("on_start bug")

    start = time.monotonic()
    with pytest.raises(RuntimeError, match="on_start bug"):
        run_scan(cmd(tmp_path / "slow.pdf", tmp_path / "o"), tmp_path / "o", on_start=broken)
    assert time.monotonic() - start < 10
    assert seen[0].poll() is not None  # killed, not left sleeping for 30 s


def test_exception_during_the_wait_kills_the_scanner(tmp_path, monkeypatch):
    seen = []

    def interrupted_wait(self, timeout=None):
        monkeypatch.undo()  # kill_tree's own wait must work
        seen.append(self)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "wait", interrupted_wait)
    with pytest.raises(KeyboardInterrupt):
        run_scan(cmd(tmp_path / "slow.pdf", tmp_path / "o"), tmp_path / "o")
    assert seen[0].poll() is not None
