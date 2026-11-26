import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from tabapp.scan import (AUDIVERIS_URL, SCAN_SUFFIXES, ScanError, ScanReport, ScanResult, audiveris_command,
                         audiveris_export_command, find_audiveris, kill_tree, progress_message,
                         read_scan_output, run_scan, transcribe)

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


NO_SPLIT = "org.audiveris.omr.sheet.ProcessingSwitches.indentations=false"
NO_HAIRPINS = ["-constant", "org.audiveris.omr.sheet.curve.WedgesBuilder.minLengthLow=1000",
               "-constant", "org.audiveris.omr.sheet.curve.WedgesBuilder.minLengthHigh=1000"]
CURVED = ["-constant", "org.audiveris.omr.sheet.grid.LinesRetriever.maxSlopeDiff=0.3",
          "-constant", "org.audiveris.omr.sheet.grid.LinesRetriever.maxFilamentRotation=0.5",
          "-constant", "org.audiveris.omr.sheet.grid.StaffProjector.gapThreshold=1.2"]


def test_command_shape():
    # Movement splitting is off, or two movements overwrite each other's file; hairpins are
    # not looked for, or one of them can make Audiveris leave a whole bar out of its result.
    assert audiveris_command(Path("A.exe"), Path("in.pdf"), Path("out")) == [
        "A.exe", "-batch", "-transcribe", "-export", "-output", "out", "-constant", NO_SPLIT, *NO_HAIRPINS,
        "--", "in.pdf"]


def test_curved_page_command_shape():
    assert audiveris_command(Path("A.exe"), Path("in.jpg"), Path("again"), curved=True) == [
        "A.exe", "-batch", "-transcribe", "-export", "-output", "again", "-constant", NO_SPLIT, *NO_HAIRPINS,
        *CURVED, "--", "in.jpg"]


def test_command_for_some_sheets_only():
    assert audiveris_command(Path("A.exe"), Path("in.jpg"), Path("again"), curved=True, sheets=(1, 3)) == [
        "A.exe", "-batch", "-transcribe", "-export", "-output", "again", "-sheets", "1", "3",
        "-constant", NO_SPLIT, *NO_HAIRPINS, *CURVED, "--", "in.jpg"]


def test_export_command_shape():
    assert audiveris_export_command(Path("A.exe"), Path("out/input.omr"), Path("out"), (1, 3, 4)) == [
        "A.exe", "-batch", "-export", "-output", "out", "-sheets", "1", "3", "4",
        "-constant", NO_SPLIT, "--", str(Path("out/input.omr"))]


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


@pytest.mark.skipif(sys.platform != "win32", reason="PATHEXT is Windows-only")
@pytest.mark.parametrize("suffix", [".cmd", ".bat"])
def test_find_on_path_needs_an_exe(tmp_path, no_install, monkeypatch, suffix):
    # A script next to the app (the current folder is searched too) must never be run.
    make_exe(tmp_path / "env").rename(tmp_path / "env" / ("Audiveris" + suffix))
    make_exe(tmp_path / "bin").rename(tmp_path / "bin" / ("Audiveris" + suffix))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_audiveris() is None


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


def test_progress_message_for_the_salvage_pass():
    # The export-only pass prints no steps, only export lines.
    assert progress_message("INFO  [input]  BookManager 300  | Exporting sheet(s): [#1]") == "Finishing…"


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


def test_error_tail_is_the_last_8_lines_without_log_columns(tmp_path):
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
    assert lines[1:] == [f"line {i}" for i in range(18, 25)] + ["The collection of supported languages is empty"]


def test_error_tail_drops_stack_traces_and_repeats(tmp_path):
    code = """
        print("INFO  [p]  A 1  | first")
        print("WARN  [p]  B 2  | same")
        print("java.lang.Exception: Error in reaching step PAGE")
        print("\\tat org.audiveris.omr.CLI.main(CLI.java:1)")
        print("Caused by: java.lang.IllegalStateException")
        print("\\t... 12 more")
        print("WARN  [p]  B 2  | same")
        print("INFO  [p]  C 3  | last")
        """
    with pytest.raises(ScanError) as e:
        run_scan(python(code), tmp_path / "o")
    assert str(e.value) == "The scanner did not find any music in this file.\nfirst\nsame\nlast"


def test_error_for_a_page_without_staff_lines(tmp_path):
    with pytest.raises(ScanError) as e:
        run_scan(cmd(tmp_path / "nostaff.jpg", tmp_path / "o"), tmp_path / "o")
    lines = str(e.value).split("\n")
    assert lines[:2] == ["The scanner did not find any music in this file.",
                         "It could not find staff lines: the picture may be too small, blurred or tilted."]
    assert not any(line.startswith(("at ", "java.")) for line in lines)
    assert lines[2:] == ["fake: start", "StepException: No regularly spaced lines found", "fake: done"]


def test_scan_error_carries_every_output_line(tmp_path):
    with pytest.raises(ScanError) as e:
        run_scan(cmd(tmp_path / "preview.jpg", tmp_path / "o"), tmp_path / "o")
    assert e.value.output[0] == "fake: start" and e.value.output[-1] == "fake: done"
    assert len(e.value.output) == 11
    assert ScanError("x").output == []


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


# --- Reading the scanner's log (lines as real Audiveris 5.11 printed them for a phone photo) ---

REAL_PHOTO_LINES = [
    r"INFO  [input]                  Book 560  | 2 sheets in C:\Users\x\scan-1\input.jpg",
    "INFO  [input]           ScaleBuilder 230  | Scale{ interline(10,11,12) line(1,2,4) beam(9)}",
    "WARN  [input]            ClefBuilder 300  | Staff#1 no recognized header clef.",
    "WARN  [input]            ClefBuilder 300  | Staff#4 no recognized header clef.",
    "WARN  [input]            ClefBuilder 300  | Staff#5 no recognized header clef.",
    "INFO  [input#2]         ScaleBuilder 230  | Scale{ interline(5,6,7) line(1,1,2) beam(4)}",
    "WARN  [input#2]  StepException: No regularly spaced lines found",
    "WARN  [input#2]            SheetStub 700  | Sheet input#2 flagged as invalid.",
    "WARN  [input]                    CLI 420  | Exception occurred java.lang.Exception: Error in reaching step PAGE",
]


def test_read_scan_output_on_real_lines():
    report = read_scan_output(REAL_PHOTO_LINES)
    assert report == ScanReport(sheets=2, invalid_sheets=(2,), interline=11, clefless_staves=3)
    assert report.valid_sheets == (1,)


def test_read_scan_output_of_a_single_sheet():
    report = read_scan_output(["INFO  [p]  StepMonitoring 98  | HEADS", "fake: done"])
    assert report == ScanReport(sheets=None, invalid_sheets=(), interline=None, clefless_staves=0)
    assert report.valid_sheets == ()


def test_read_scan_output_names_the_bars_the_export_lost():
    # Real Audiveris 5.11 lines: an error inside its export leaves the whole bar out of the file.
    lines = ["INFO  [input]           PartwiseBuilder 2707 | Exporting sheet(s): [#1]",
             "WARN  [input]           PartwiseBuilder 2229 | Error visiting Measure{#12} in {Page#1.1}",
             'java.lang.NullPointerException: Cannot invoke "org.audiveris.omr.math.Rational.compareTo('
             'org.audiveris.omr.math.Rational)" because "w1.timeOffset" is null',
             "WARN  [input]           PartwiseBuilder 2229 | Error visiting Measure{#5} in {Page#1.1}",
             "WARN  [input]           PartwiseBuilder 2229 | Error visiting Measure{#5} in {Page#1.1}"]
    assert read_scan_output(lines).lost_measures == (5, 12)
    assert read_scan_output(REAL_PHOTO_LINES).lost_measures == ()


def test_valid_sheets_leave_out_every_invalid_one():
    lines = ["INFO  [b]  Book 560  | 5 sheets in b.pdf",
             "WARN  [b#4]  SheetStub 700  | Sheet b#4 flagged as invalid.",
             "WARN  [b#2]  SheetStub 700  | Sheet b#2 flagged as invalid."]
    report = read_scan_output(lines)
    assert report.invalid_sheets == (2, 4) and report.valid_sheets == (1, 3, 5)


# --- Transcribing, with the salvage pass ---

def export_cmd(out):
    """An export command for the fake engine, like ``audiveris_export_command``."""
    return lambda book, sheets: [*FAKE, "-batch", "-export", "-output", str(out),
                                 "-sheets", *map(str, sheets), "--", str(book)]


def test_transcribe_a_normal_page(tmp_path):
    out = tmp_path / "o"
    result = transcribe(cmd(tmp_path / "page.pdf", out), export_cmd(out), out)
    assert isinstance(result, ScanResult)
    assert [f.name for f in result.files] == ["page.mxl"] and result.skipped_sheets == ()
    assert result.report == ScanReport(sheets=None, invalid_sheets=(), interline=None, clefless_staves=0)


def test_transcribe_salvages_the_good_sheets(tmp_path):
    out = tmp_path / "o"
    started, lines = [], []
    result = transcribe(cmd(tmp_path / "preview.jpg", out), export_cmd(out), out,
                        on_start=started.append, on_output=lines.append)
    assert result.files == [out / "preview.mxl"]
    assert result.skipped_sheets == (2,)
    assert result.report == ScanReport(sheets=2, invalid_sheets=(2,), interline=11, clefless_staves=3)
    # Both processes were reported, so a caller could stop either.
    assert len(started) == 2 and all(isinstance(p, subprocess.Popen) for p in started)
    assert any("exported to" in line for line in lines)  # pass 2's output reached the caller


def test_transcribe_re_raises_the_first_error_when_salvage_fails(tmp_path):
    out = tmp_path / "o"
    bad_export = lambda book, sheets: export_cmd(out)(book, [2])  # noqa: E731 - the fake refuses sheet 2
    with pytest.raises(ScanError) as e:
        transcribe(cmd(tmp_path / "preview.jpg", out), bad_export, out)
    assert str(e.value).startswith("The scanner did not find any music in this file.")
    assert "flagged as invalid" in str(e.value) and "no such sheet" not in str(e.value)


def test_no_salvage_without_a_saved_book(tmp_path):
    out = tmp_path / "o"
    code = """
        print("INFO  [b]  Book 560  | 2 sheets in b.pdf")
        print("WARN  [b#2]  SheetStub 700  | Sheet b#2 flagged as invalid.")
        """
    calls = []
    with pytest.raises(ScanError, match="did not find any music"):
        transcribe(python(code), lambda book, sheets: calls.append(book) or ["x"], out)
    assert calls == []


def test_no_salvage_when_no_sheet_was_good(tmp_path):
    out = tmp_path / "o"
    code = f"""
        from pathlib import Path
        Path({str(out)!r}, "b.omr").write_text("x")
        print("INFO  [b]  Book 560  | 1 sheets in b.pdf")
        print("WARN  [b#1]  SheetStub 700  | Sheet b#1 flagged as invalid.")
        """
    calls = []
    with pytest.raises(ScanError, match="did not find any music"):
        transcribe(python(code), lambda book, sheets: calls.append(book) or ["x"], out)
    assert calls == []


@pytest.mark.parametrize("stem, text", [("slow", "took too long"), ("nostaff", "did not find any music")])
def test_other_failures_are_not_salvaged(tmp_path, stem, text):
    out = tmp_path / "o"
    calls = []
    with pytest.raises(ScanError, match=text):
        transcribe(cmd(tmp_path / f"{stem}.pdf", out), lambda book, sheets: calls.append(book) or ["x"], out,
                   timeout=1 if stem == "slow" else 60)
    assert calls == []


def test_a_bar_lost_by_the_salvage_run_is_reported(tmp_path):
    out = tmp_path / "o"
    code = f"""
        from pathlib import Path
        print("WARN  [x]  PartwiseBuilder 2229 | Error visiting Measure{{#7}} in {{Page#1.1}}")
        Path({str(out)!r}, "preview.mxl").write_text("x")
        """
    result = transcribe(cmd(tmp_path / "preview.jpg", out), lambda book, sheets: python(code), out)
    assert result.skipped_sheets == (2,) and result.report.lost_measures == (7,)
    assert result.report.clefless_staves == 3  # still the first run's findings


# --- Transcribing a curved page: the second reading ---

def again_cmd(src, seen=None):
    """A second-reading command builder for the fake engine: ``(folder, sheets) -> command``."""
    def build(folder, sheets):
        if seen is not None:
            seen.append((folder, tuple(sheets)))
        chosen = ["-sheets", *map(str, sheets)] if sheets else []
        return [*FAKE, "-output", str(folder), *chosen, *CURVED, "--", str(src)]
    return build


def no_export(book, sheets):
    raise AssertionError("the salvage run must not be needed")


def test_a_curved_page_is_read_a_second_time(tmp_path):
    out, src = tmp_path / "o", tmp_path / "curved.jpg"
    started, seen, retried = [], [], []
    result = transcribe(cmd(src, out), no_export, out, retry_command=again_cmd(src, seen),
                        on_start=started.append, on_retry=lambda: retried.append(len(started)))
    again = tmp_path / "o-curved"
    assert seen == [(again, ())]  # its own folder, next to the first one; every sheet
    assert result.files == [again / "curved" / "curved.mxl"]
    assert result.report.clefless_staves == 0 and result.skipped_sheets == ()
    assert len(started) == 2 and retried == [1]  # told after the first run, before the second


def test_second_reading_output_reaches_the_caller(tmp_path):
    out, src = tmp_path / "o", tmp_path / "curved.jpg"
    lines = []
    transcribe(cmd(src, out), no_export, out, retry_command=again_cmd(src), on_output=lines.append)
    assert lines == ["fake: start", "WARN  [x#1]  ClefBuilder 300  | Staff#1 no recognized header clef.",
                     "WARN  [x#1]  ClefBuilder 300  | Staff#2 no recognized header clef.", "fake: done",
                     "fake: start", "fake: done"]


@pytest.mark.parametrize("stem", ["curvedsame", "curvedbroken"])
def test_the_first_reading_is_kept_when_the_second_is_no_better(tmp_path, stem):
    out, src = tmp_path / "o", tmp_path / f"{stem}.jpg"
    started = []
    result = transcribe(cmd(src, out), no_export, out, retry_command=again_cmd(src), on_start=started.append)
    assert result.files == [out / stem / f"{stem}.mxl"]
    assert result.report.clefless_staves == 2 and len(started) == 2


def test_no_second_reading_when_every_clef_was_read(tmp_path):
    out, src = tmp_path / "o", tmp_path / "page.pdf"
    seen, retried = [], []
    result = transcribe(cmd(src, out), no_export, out, retry_command=again_cmd(src, seen),
                        on_retry=lambda: retried.append(1))
    assert seen == [] and retried == [] and result.files == [out / "page" / "page.mxl"]


def test_a_curved_photo_with_a_hidden_preview_needs_no_salvage_run(tmp_path):
    # The second reading is given the good sheets only, so the picture without music
    # cannot spoil it and the export-only run is never needed.
    out, src = tmp_path / "o", tmp_path / "previewcurved.jpg"
    started, seen = [], []
    result = transcribe(cmd(src, out), no_export, out, retry_command=again_cmd(src, seen),
                        on_start=started.append)
    again = tmp_path / "o-curved"
    assert seen == [(again, (1,))]
    assert result.files == [again / "previewcurved.mxl"]
    assert result.skipped_sheets == (2,) and result.report.clefless_staves == 0
    assert result.report.interline == 11 and len(started) == 2


def test_the_salvage_run_follows_a_second_reading_that_failed(tmp_path):
    out, src = tmp_path / "o", tmp_path / "preview.jpg"
    started = []
    result = transcribe(cmd(src, out), export_cmd(out), out, retry_command=again_cmd(src),
                        on_start=started.append)
    assert result.files == [out / "preview.mxl"] and result.skipped_sheets == (2,)
    assert result.report.clefless_staves == 3 and len(started) == 3


def test_nothing_to_salvage_is_still_the_first_error_after_a_second_reading(tmp_path):
    out, src = tmp_path / "o", tmp_path / "preview.jpg"
    bad_export = lambda book, sheets: export_cmd(out)(book, [2])  # noqa: E731 - the fake refuses sheet 2
    with pytest.raises(ScanError) as e:
        transcribe(cmd(src, out), bad_export, out, retry_command=again_cmd(src))
    assert str(e.value).startswith("The scanner did not find any music in this file.")
    assert "no such sheet" not in str(e.value)


def test_a_second_reading_that_takes_too_long_keeps_the_first(tmp_path):
    out, src = tmp_path / "o", tmp_path / "curved.jpg"
    sleeper = lambda folder, sheets: python("import time; time.sleep(30)")  # noqa: E731
    result = transcribe(cmd(src, out), no_export, out, retry_command=sleeper, timeout=3)
    assert result.files == [out / "curved" / "curved.mxl"] and result.report.clefless_staves == 2
