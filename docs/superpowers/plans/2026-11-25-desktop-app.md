# Tab Solver Desktop App (Plan 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Windows desktop app, `TabSolver.exe`, that opens MusicXML or a scanned PDF/image, shows the solver's tab, lets the player pin alternatives with a click, and exports the result.

**Architecture:** A new package `tabapp` wraps the finished `tabsolver` library. One thread-safe `Session` object owns the open document, instrument, pins and solution and produces a single JSON "view". A standard-library HTTP server and a pywebview bridge are two thin doors into that `Session`; the page (plain HTML/CSS/JS, no build step) only draws the view and sends commands. Scans are converted by running Audiveris as an external process.

**Tech Stack:** Python 3.10+ standard library for everything except the window (`pywebview` 6.x) and the build (`pyinstaller` 6.x). `pytest` for tests. No JavaScript dependencies.

**Spec:** `docs/superpowers/specs/2026-11-25-desktop-app-design.md`

## Global Constraints

- `tabsolver` keeps zero runtime dependencies and never imports `tabapp`. The only `tabsolver` files this plan may touch are `musicxml.py` (Task 3, two additive functions) and `solver.py` (Task 1, speed only, results identical).
- `tabapp` imports `webview` only inside `tabapp/desktop.py`, and only inside functions, so every other module and every test runs without pywebview installed.
- All decisions about what is shown are made in Python. JavaScript draws the view and sends commands; it never computes placements, costs, flags or labels.
- No third-party JavaScript, fonts, images or network requests in the page. Everything is served from `src/tabapp/web/`.
- The HTTP server binds `127.0.0.1` only. Every `/api/` request must carry the per-run token (header `X-App-Token`, or `token` query parameter on the two download routes) and a `Host` header of `127.0.0.1:<port>` or `localhost:<port>`; otherwise 403.
- File-system paths never arrive over HTTP. Only the pywebview bridge passes paths, taken from native dialogs.
- Messages of `SessionError` are written for the player (plain words, no tracebacks, no class names). Every one that reaches the page is also logged with its traceback.
- Tests run from the repo root with `python -m pytest`, need no network, no Audiveris, no pywebview and no display. App tests live in `tests/app/`.
- The app's data folder is `data_dir()` (Task 2). Tests never write outside pytest's `tmp_path`; they set `TABSOLVER_HOME`.
- Fret numbers, string numbers and pins mean what they mean in the solver plan: string 1 is the highest-sounding course on a guitar, frets are relative to the capo.
- Every module has a module docstring stating its responsibility; public functions and classes have docstrings; non-obvious rules carry a WHY comment.
- Commit after every task. Commit messages end with the trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **A scan that produces nothing** (Audiveris fails, times out, or finds no music). The scan state becomes `error` with a readable message; the previously open document is untouched. Task 5, `test_failed_scan_keeps_previous_document`.
2. **An instrument change that invalidates pins.** The pins that no longer fit are dropped and reported in `notices`; nothing raises. Task 3, `test_instrument_change_drops_stale_pins`.
3. **A file with several parts.** The view lists the part names; choosing another part re-reads the file and clears pins. Task 3, `test_changing_part_rereads_and_clears_pins`.
4. **A file that is not music** (a renamed text file, broken XML, a zip without a score). The command fails with a readable message and the previous document stays open. Task 3 `test_unreadable_file_keeps_previous_document`, Task 6 `test_bad_upload_returns_400`.
5. **File names with spaces and non-ASCII letters** (`Canción (1).musicxml`, a OneDrive folder). Open, scan, export and project save all work. Task 4 `test_export_names_keep_unicode`, Task 6 `test_upload_with_unicode_name`.

---

## File Structure

| File | Responsibility |
| --- | --- |
| `src/tabsolver/solver.py` | (modify) faster, identical search. |
| `src/tabsolver/musicxml.py` | (modify) add `list_parts`, `to_plain_xml`. |
| `src/tabapp/__init__.py` | `__version__ = "0.1.0"`, package docstring. |
| `src/tabapp/settings.py` | `data_dir()`, `Settings`. |
| `src/tabapp/applog.py` | `setup_logging()`. |
| `src/tabapp/resources.py` | `web_dir()`, `sample_path()`; works from source and frozen. |
| `src/tabapp/instrument_config.py` | `InstrumentConfig`, `preset_list()`. |
| `src/tabapp/viewmodel.py` | `build_score_view()`, `format_beat()`. |
| `src/tabapp/project.py` | `.tabproj` read/write. |
| `src/tabapp/scan.py` | Audiveris discovery and execution. |
| `src/tabapp/session.py` | `Session`, `SessionError`. |
| `src/tabapp/server.py` | `AppServer`, `make_server()`. |
| `src/tabapp/desktop.py` | `Bridge`, `run_desktop()`. |
| `src/tabapp/__main__.py` | `main()`: desktop, `--browser`, `--selftest`. |
| `src/tabapp/web/index.html`, `style.css`, `api.js`, `tabview.js`, `app.js` | The page. |
| `src/tabapp/samples/study.musicxml` | Copy of `tests/fixtures/study.musicxml`. |
| `packaging/launcher.py`, `packaging/TabSolver.spec`, `packaging/build.ps1`, `packaging/make_icon.py`, `packaging/icon.ico` | The Windows build. |
| `tests/app/…` | One test file per module, plus `fake_audiveris.py` and `conftest.py`. |
| `README.md`, `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/SOLVER.md`, `docs/API.md`, `docs/DEVELOPMENT.md`, `docs/TROUBLESHOOTING.md`, `docs/DECISIONS.md` | Documentation (Task 10). |

---

### Task 1: Solver speed with identical results

**Files:**
- Modify: `src/tabsolver/solver.py`
- Test: `tests/test_solver_speed.py`, `tests/test_solver_oracle.py`

**Interfaces:**
- Consumes: `solve`, `shapes_for`, `shape_cost`, `move_cost`, `moments`, `Weights` as built by Plan 1.
- Produces: no interface change. `solve()` returns the same `Solution` (placements, flags, alternatives, `total_cost` to 1e-9) as before for every input.

Background: the forward and backward passes compare every shape of a moment with every shape of its neighbour. `move_cost(a, b)` depends on `a` only through (1) `a.position` and (2) `a`'s placements of the note ids also present in `b`. So the shapes of the previous moment can be collapsed into groups keyed by `(position, placements of the shared ids)`, keeping for each group the lowest path cost and, on a tie, the shape that comes first in `shapes_for` order. Each shape of the next moment then looks at groups, not shapes. The backward pass is the mirror image. This is exact, not a heuristic.

- [ ] **Step 1: Write the oracle test** `tests/test_solver_oracle.py`. It contains its own plain dynamic programme `brute_force(score, inst, weights) -> (total_cost, {note_id: (string, fret)})` written directly from `moments`, `shapes_for`, `shape_cost`, `move_cost` (all shapes × all shapes, ties to the earlier shape, traced back from the cheapest final shape, earlier shape on a tie). It builds 40 scores with `random.Random(seed)` for seeds 0–39, moment by moment: 12 moments, one per quarter note; each moment draws 1–3 distinct pitches from MIDI 45–72, and with probability 0.3 its lowest note lasts 2 quarters instead of 1. A draw is repeated (up to 50 times) until `shapes_for` is non-empty for the moment's sounding notes (the new notes plus a note still held from the previous moment). The oracle covers the all-playable case only: a score whose oracle cost is infinite (a held note that no consistent fingering can keep) is skipped; assert at least 25 of the 40 were not skipped. For each remaining score assert `solve().total_cost == pytest.approx(oracle_cost, abs=1e-9)` and equal `(string, fret)` for every note.
- [ ] **Step 2: Run it against the current solver. Expected: PASS** (it pins today's behaviour before any change). If it fails, stop and report: the oracle or the solver is wrong.
- [ ] **Step 3: Write the speed test** `tests/test_solver_speed.py`:

```python
BASS = [48, 45, 41, 43]                                # C3 A2 F2 G2, one whole note per bar
CHORDS = [(55, 60, 64), (57, 60, 64), (57, 60, 65), (55, 59, 62)]

def dense_piece(bars):
    notes, nid = [], 0
    for bar in range(bars):
        notes.append(note(nid, BASS[bar % 4], onset=bar * 4, dur=4)); nid += 1
        for beat in range(4):
            for p in CHORDS[bar % 4]:
                notes.append(note(nid, p, onset=bar * 4 + beat, dur=1)); nid += 1
    return Score.of(notes)

def test_dense_piece_solves_quickly():
    score = dense_piece(48)                             # 192 moments, 4 sounding notes each
    start = time.perf_counter()
    sol = solve(score, PRESETS["guitar"])
    elapsed = time.perf_counter() - start
    assert not [f for f in sol.flags if f.kind == "unplayable"]
    assert len(sol.placements) == len(score.notes)
    assert elapsed < 4.0
```

- [ ] **Step 4: Run it and record the time before any change** in the task report (it may already pass; record the number either way).
- [ ] **Step 5: Implement the grouping in both passes of `solver.py`.** Also compute `shape_cost` once per shape. Add no other cache unless the speed test still fails; if you add one, say so in the report.
- [ ] **Step 6: Run `python -m pytest`. Expected: every existing test, the oracle and the speed test PASS.** Record the after time in the report.
- [ ] **Step 7: Commit** `perf: group shapes by hand position in the solver passes`

---

### Task 2: App foundations

**Files:**
- Create: `src/tabapp/__init__.py`, `src/tabapp/settings.py`, `src/tabapp/applog.py`, `src/tabapp/resources.py`, `src/tabapp/instrument_config.py`, `src/tabapp/samples/study.musicxml` (byte copy of `tests/fixtures/study.musicxml`), `tests/app/conftest.py`
- Modify: `pyproject.toml`, `.gitignore`
- Test: `tests/app/test_settings.py`, `tests/app/test_instrument_config.py`, `tests/app/test_resources.py`

**Interfaces:**
- Consumes: `tabsolver.instrument.PRESETS`, `custom`, `Instrument`
- Produces:

```python
# settings.py
APP_NAME = "TabSolver"
def data_dir() -> Path        # $TABSOLVER_HOME if set, else %APPDATA%\TabSolver, else ~/.tabsolver; created if missing
@dataclass
class Settings:
    audiveris_path: str = ""              # "" means auto-detect
    instrument: dict | None = None        # last InstrumentConfig.to_dict()
    @classmethod
    def load(cls, path: Path | None = None) -> "Settings"   # default path: data_dir() / "settings.json"
    def save(self, path: Path | None = None) -> None        # atomic: write "<name>.tmp", then os.replace

# applog.py
def setup_logging(debug: bool = False) -> Path   # data_dir()/logs/app.log, RotatingFileHandler 1 MB x 3, logger "tabapp"; idempotent; returns the file

# resources.py
def web_dir() -> Path          # .../tabapp/web
def sample_path() -> Path      # .../tabapp/samples/study.musicxml

# instrument_config.py
@dataclass(frozen=True)
class InstrumentConfig:
    preset: str | None = "guitar"          # key of PRESETS, or None for a custom tuning
    tuning: str = "E2 A2 D3 G3 B3 E4"      # highest-numbered string first; used only when preset is None
    frets: int = 19
    capo: int = 0
    open_reach: int = 5
    barre_reach: int = 4
    octave_shift: int | None = None        # None = auto
    @classmethod
    def from_preset(cls, name: str) -> "InstrumentConfig"
    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> "InstrumentConfig"
    def to_dict(self) -> dict
    def build(self) -> Instrument
    def tuning_text(self) -> str
def preset_list() -> list[dict]   # PRESETS order; keys id, name, tuning, frets, open_reach, barre_reach
```

Rules:
- `Settings.load`: a missing file gives defaults. A file that is not valid JSON, or not a JSON object, is renamed to `settings.json.bad` and defaults are returned. Unknown keys are ignored; a key of the wrong type falls back to its default.
- `from_preset(name)` copies `frets`, `open_reach`, `barre_reach` and the tuning text from the preset; unknown name raises `ValueError("Unknown instrument: <name>")`.
- `from_dict` ignores unknown keys, takes missing keys from the dataclass defaults, and raises `ValueError` when a number field is not an `int` (bools are rejected) or `preset`/`tuning` is not a string/None. `octave_shift` must be `None` or an int from -3 to 3.
- `build()`: with a preset, `dataclasses.replace(PRESETS[preset], frets=…, capo=…, open_reach=…, barre_reach=…)`; without, `custom(tuning, frets=…, capo=…, open_reach=…, barre_reach=…)`. Any `ValueError` from the solver passes through.
- `tuning_text()`: the preset's tuning (pitch names, highest-numbered string first, space separated) or `tuning` normalised the same way.
- `web_dir()`/`sample_path()` resolve relative to `resources.py`'s own `__file__` (this also works in a PyInstaller build when the data folders are collected under `tabapp/`).
- `pyproject.toml`: add `[project.optional-dependencies] app = ["pywebview>=6"]`, `build = ["pyinstaller>=6"]`; add `[project.gui-scripts] tab-solver-app = "tabapp.__main__:main"`; add `[tool.setuptools.package-data] tabapp = ["web/*", "samples/*"]`. `.gitignore` gains `build/`, `dist/`.
- `tests/app/conftest.py`: an autouse fixture that sets `TABSOLVER_HOME` to `tmp_path / "home"` with `monkeypatch`.

- [ ] **Step 1: Write the failing tests.** Required tests and their assertions:

```python
# test_settings.py
def test_data_dir_honours_env(tmp_path): assert data_dir() == tmp_path / "home" and data_dir().is_dir()
def test_round_trip(): s = Settings(audiveris_path="C:/x/Audiveris.exe", instrument={"preset": "bass-4"}); s.save(); assert Settings.load() == s
def test_missing_file_gives_defaults(): assert Settings.load() == Settings()
def test_corrupt_file_is_set_aside():   # write "{not json"; load() == Settings(); settings.json.bad exists; settings.json does not
def test_wrong_types_fall_back():       # {"audiveris_path": 5, "instrument": "x", "extra": 1} -> Settings()

# test_instrument_config.py
def test_default_is_standard_guitar(): inst = InstrumentConfig().build(); assert inst.open_strings == PRESETS["guitar"].open_strings and inst.written_octave_shift == -1
def test_from_preset_copies_numbers(): c = InstrumentConfig.from_preset("bass-5"); assert (c.frets, c.open_reach, c.barre_reach) == (20, 4, 3) and c.tuning_text() == "B0 E1 A1 D2 G2"
def test_overrides_apply_to_preset(): inst = replace(InstrumentConfig(), capo=2, open_reach=6).build(); assert (inst.capo, inst.open_reach) == (2, 6)
def test_custom_tuning(): c = InstrumentConfig(preset=None, tuning="G4  C4 E4 A4", frets=12); assert c.build().open_strings == (69, 64, 60, 67) and c.tuning_text() == "G4 C4 E4 A4"
def test_dict_round_trip(): c = InstrumentConfig(preset=None, tuning="D2 A2 D3 G3 B3 E4", capo=3, octave_shift=-1); assert InstrumentConfig.from_dict(c.to_dict()) == c
@pytest.mark.parametrize("bad", [{"frets": "19"}, {"capo": True}, {"preset": 3}, {"octave_shift": 9}, {"octave_shift": "auto"}])
def test_from_dict_rejects(bad): raises ValueError
def test_from_dict_ignores_unknown_keys(): assert InstrumentConfig.from_dict({"nope": 1}) == InstrumentConfig()
def test_bad_values_fail_at_build(): raises ValueError for InstrumentConfig(capo=19).build() and InstrumentConfig(preset=None, tuning="H2").build()
def test_unknown_preset(): raises ValueError for InstrumentConfig.from_preset("lute")
def test_preset_list(): ids == list(PRESETS); first == {"id": "guitar", "name": "guitar", "tuning": "E2 A2 D3 G3 B3 E4", "frets": 19, "open_reach": 5, "barre_reach": 4}

# test_resources.py
def test_sample_matches_fixture(): sample_path().read_bytes() == (repo / "tests/fixtures/study.musicxml").read_bytes()
def test_web_dir_is_inside_package(): web_dir().parent.name == "tabapp"
def test_setup_logging_writes_to_data_dir(): p = setup_logging(); logging.getLogger("tabapp").error("boom"); flush handlers; "boom" in p.read_text(); calling setup_logging() twice leaves exactly one file handler on the "tabapp" logger
```

- [ ] **Step 2: Run `python -m pytest tests/app -v`. Expected: FAIL (no module).**
- [ ] **Step 3: Implement the five modules and the config changes.** Create `src/tabapp/web/` with a one-line placeholder `index.html` so `web_dir()` exists (Task 7 replaces it). In `test_setup_logging…` close and remove the handlers at the end so Windows can delete `tmp_path`.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS, whole suite.**
- [ ] **Step 5: Commit** `feat(app): settings, logging, resources and instrument config`

---

### Task 3: Session core and the view

**Files:**
- Modify: `src/tabsolver/musicxml.py`
- Create: `src/tabapp/viewmodel.py`, `src/tabapp/session.py`
- Test: `tests/test_musicxml_parts.py`, `tests/app/test_viewmodel.py`, `tests/app/test_session.py`

**Interfaces:**
- Consumes: `read_score`, `_load_tree`, `solve`, `Solution`, `Flag`, `moments`, `pitch_name`, `pitch_letter`, `InstrumentConfig`, `preset_list`, `Settings`, `sample_path`
- Produces:

```python
# tabsolver/musicxml.py (additions)
def list_parts(path: Path) -> list[str]              # one display name per <part>, in document order
def to_plain_xml(src: Path, dst: Path) -> None       # .mxl or text in, uncompressed XML with declaration out

# viewmodel.py
def format_beat(beat: Fraction) -> str               # "1", "2.5", "1.333"
def build_score_view(score: Score, solution: Solution, inst: Instrument,
                     pins: Mapping[int, tuple[int, int]]) -> dict

# session.py
class SessionError(Exception): ...
class Session:
    def __init__(self, settings: Settings | None = None, *, work_dir: Path | None = None) -> None
    def view(self) -> dict
    def open_path(self, path: Path, display_name: str | None = None) -> dict
    def open_bytes(self, name: str, data: bytes) -> dict
    def open_sample(self) -> dict
    def set_instrument(self, data: Mapping[str, object]) -> dict
    def pin(self, note_id: int, string: int, fret: int) -> dict
    def unpin(self, note_id: int) -> dict
    def clear_pins(self) -> dict
    def close(self) -> None
```

`list_parts`: the name is the `<part-name>` of the `<score-part>` whose `id` matches the part; when missing or blank, `Part N` (1-based). Same file handling and same `score-timewise` error as `read_score`.

`build_score_view` returns exactly these keys:

```python
{
  "string_labels": ["E", "B", "G", "D", "A", "E"],     # pitch_letter(open + capo), string 1 first
  "moments": [{
      "index": 0, "measure": "1", "beat": "1", "onset": 0.0,
      "flag": None,                                     # "unplayable" | "close_call" | None; unplayable wins
      "notes": [{                                       # the notes STARTING at this moment, by id
          "id": 0, "name": "E4", "duration": 1.0, "grace": False,
          "placed": True, "string": 1, "fret": 0, "finger": 0,   # None, None, None when not placed
          "pinned": False,
          "alternatives": [{"string": 1, "fret": 0, "extra": 0.0}],  # [] when not placed; extra rounded to 2 places
      }],
  }],
  "flags": [{"kind": "unplayable", "reason": "held_note", "measure": "4", "beat": "3",
             "note_ids": [15], "message": "…", "moment": 13}],   # moment = index of the moment whose starting ids contain note_ids[0]
  "stats": {"notes": 15, "placed": 15, "unplayable": 1, "close_calls": 0, "cost": 12.34},   # cost rounded to 2 places
  "hints": [],
}
```

`hints` holds the single string `Most notes are outside this instrument's range. Try another Octave setting or a different instrument.` when the note ids of `out_of_range` flags number more than half of all notes; otherwise it is empty. `measure` and `beat` of a moment come from its first starting note.

`Session.view()` returns exactly these keys:

```python
{
  "app": {"version": "0.1.0"},
  "document": None,            # or {"name": "study.musicxml", "kind": "musicxml", "parts": ["Guitar"], "part": 0, "has_original": False}
  "instrument": {…InstrumentConfig.to_dict(), "name": "guitar", "tuning_text": "E2 A2 D3 G3 B3 E4", "string_count": 6},   # name = Instrument.name
  "presets": preset_list(),
  "score": None,               # or build_score_view(...)
  "pins": {"0": [2, 5]},       # keys are note ids as strings
  "notices": [],               # one-shot messages; returned once, then cleared
  "scan": {"state": "idle", "message": "", "file": ""},          # Task 5 makes this live
  "scanner": {"path": "", "found": False, "download_url": ""},   # Task 5 makes this live
}
```

Session rules:
- One `threading.RLock` guards every public method.
- `work_dir` defaults to a fresh `tempfile.mkdtemp(prefix="tabsolver-")`; `close()` removes it. The opened file is normalised with `to_plain_xml` into `work_dir/source.musicxml`; the session reads from that copy from then on.
- `open_path` dispatches on the lower-cased suffix: `.musicxml`, `.xml`, `.mxl` open as music. Any other suffix raises `SessionError("Cannot open <name>: this file type is not supported.")` (Tasks 4 and 5 add `.tabproj` and scans). `display_name` defaults to `path.name`.
- `open_bytes` writes `data` to `work_dir/upload/<safe name>` and calls `open_path` with `display_name=name`. The safe name is `upload` + the original suffix, so no user-supplied text reaches the file system.
- Opening is all-or-nothing: the new file is read, its parts listed and its first solve completed before any session field changes. A failure raises `SessionError("Cannot open <name>: <reason>")` and leaves the previous document, pins and solution as they were. `<reason>` is the `ValueError` text, or `the file is not valid MusicXML.` for XML parse errors and bad zips, or `the file does not exist.` for a missing file.
- A successful open clears pins, selects part 0, and keeps the current instrument.
- Reading uses `read_score(source, part=part, octave_shift=cfg.octave_shift, default_octave_shift=inst.written_octave_shift)`.
- `set_instrument(data)`: `data` holds `InstrumentConfig` fields and optionally `"part"`. Missing fields keep their current value. When `"preset"` is present and differs from the current preset and names a preset, start from `InstrumentConfig.from_preset(...)` for `frets`, `open_reach`, `barre_reach`, then apply the other fields in `data`. When `"preset"` is present and is `None` (custom) and `data` has no `"tuning"`, the tuning becomes the current `tuning_text()`, so switching to custom starts from the instrument on screen. Build the instrument first; any `ValueError` becomes `SessionError` with the same text and nothing changes. A `part` outside the list raises `SessionError("This file has no part <n>.")`. The accepted config is stored in `settings.instrument` and saved.
- After a change the score is re-read and re-solved. Pins are then filtered: all are dropped when the part changed; otherwise a pin is dropped when its note id is gone or its `(string, fret)` is not in `inst.positions(pitch)`. When `n > 0` pins were dropped, `notices` gains `Removed 1 pin that no longer fits.` or `Removed <n> pins that no longer fit.`
- A new session starts from `settings.instrument` when that builds; otherwise from `InstrumentConfig()`.
- `pin` validates: no document → `SessionError("Open a piece first.")`; unknown note → `SessionError("That note is not in this piece.")`; position not available → `SessionError("That note cannot be played on string <s>, fret <f>.")`. Then re-solve. `unpin` of an unpinned note is not an error. With no document, `unpin` and `clear_pins` return the view unchanged.
- `open_sample()` is `open_path(sample_path(), "Sample study.musicxml")`.
- Every `SessionError` raised is logged with `logging.getLogger("tabapp").exception` when it wraps another exception.

- [ ] **Step 1: Write the failing tests.** Required tests:

```python
# tests/test_musicxml_parts.py  (uses helpers.xml_score / xml_note)
def test_list_parts_single(tmp_path):  # xml_score output has one part with no usable name -> ["Part 1"] unless helpers set a <part-name>; assert len == 1
def test_list_parts_names_and_fallback(tmp_path):
    # hand-written score-partwise with <score-part id="P1"><part-name>Guitar</part-name>, <score-part id="P2"><part-name></part-name>
    assert list_parts(p) == ["Guitar", "Part 2"]
def test_to_plain_xml_from_mxl(tmp_path):  # build an .mxl as in test_reads_mxl; to_plain_xml; read_score(dst) == read_score(src); dst text starts with "<?xml"
def test_list_parts_rejects_timewise(tmp_path): raises ValueError match "score-timewise"

# tests/app/test_viewmodel.py
def test_format_beat(): assert [format_beat(Fraction(x)) for x in (1, Fraction(5, 2), Fraction(4, 3))] == ["1", "2.5", "1.333"]
def test_view_of_a_scale():   # seq(48, 50, 52) on guitar
    v = build_score_view(score, solve(score, G), G, {})
    assert v["string_labels"] == ["E", "B", "G", "D", "A", "E"]
    assert [(m["index"], m["beat"]) for m in v["moments"]] == [(0, "1"), (1, "2"), (2, "3")]
    n = v["moments"][0]["notes"][0]
    assert (n["id"], n["name"], n["placed"], n["string"], n["fret"], n["pinned"]) == (0, "C3", True, 5, 3, False)
    assert n["alternatives"][0] == {"string": 5, "fret": 3, "extra": 0.0}
    assert v["stats"]["notes"] == v["stats"]["placed"] == 3 and v["hints"] == []
def test_unplayable_note_is_listed_unplaced():   # seq(48, 100, 50)
    m = v["moments"][1]; assert m["flag"] == "unplayable"
    assert m["notes"][0] == {"id": 1, "name": "E7", "duration": 1.0, "grace": False, "placed": False, "string": None, "fret": None, "finger": None, "pinned": False, "alternatives": []}
    assert v["flags"][0]["moment"] == 1 and v["flags"][0]["beat"] == "2" and v["stats"]["unplayable"] == 1
def test_close_call_marks_moment(): v for seq(64); v["moments"][0]["flag"] == "close_call"; v["stats"]["close_calls"] == 1
def test_pinned_flag_and_capo_labels():
    capo = custom("E2 A2 D3 G3 B3 E4", capo=2); v for seq(66) with pins {0: (1, 0)}
    assert v["string_labels"][0] == "F#" and v["moments"][0]["notes"][0]["pinned"] is True
def test_range_hint(): v for seq(100, 101, 48); v["hints"] == ["Most notes are outside this instrument's range. Try another Octave setting or a different instrument."]
def test_view_is_json_serialisable(): json.dumps(v) works for the study fixture

# tests/app/test_session.py   (STUDY = tests/fixtures/study.musicxml; fixture `session` yields Session() and closes it)
def test_empty_session_view(session): v = session.view(); assert v["document"] is None and v["score"] is None and v["instrument"]["preset"] == "guitar" and v["instrument"]["string_count"] == 6 and [p["id"] for p in v["presets"]][0] == "guitar"
def test_open_study(session):
    v = session.open_path(STUDY)
    assert v["document"] == {"name": "study.musicxml", "kind": "musicxml", "parts": v["document"]["parts"], "part": 0, "has_original": False}
    assert v["score"]["stats"]["notes"] == 15 and v["score"]["stats"]["placed"] == 15
    assert [f["message"] for f in v["score"]["flags"] if f["kind"] == "unplayable"] == ["F would have to be let go to play B"]
def test_open_bytes_mxl_with_unicode_name(session):  # zip the study into .mxl bytes; open_bytes("Canción (1).mxl", data); document name is "Canción (1).mxl"; 15 notes
def test_pin_and_unpin(session):
    session.open_path(STUDY); v = session.pin(0, 2, 5)
    assert v["pins"] == {"0": [2, 5]}; first note of moment 0 has string 2, fret 5, pinned True
    v = session.unpin(0); assert v["pins"] == {} and first note pinned False
def test_bad_pins(session): "Open a piece first." before open; after open: pin(999, 1, 0) -> "That note is not in this piece."; pin(0, 1, 3) -> "That note cannot be played on string 1, fret 3."
def test_instrument_change_drops_stale_pins(session):
    session.open_path(STUDY); session.pin(0, 2, 5)          # E4 on string 2 fret 5
    v = session.set_instrument({"capo": 7})                  # string 2 with capo 7 starts at F#4: the pin no longer exists
    assert v["pins"] == {} and v["notices"] == ["Removed 1 pin that no longer fits."]
    assert session.view()["notices"] == []                   # one-shot
def test_set_instrument_preset_resets_numbers(session): v = session.set_instrument({"preset": "bass-4"}); assert (v["instrument"]["frets"], v["instrument"]["open_reach"], v["instrument"]["string_count"]) == (20, 4, 4)
def test_set_instrument_rejects_bad_values(session): raises SessionError for {"capo": 99}; view()["instrument"]["capo"] == 0
def test_instrument_is_remembered(tmp_path): s = Session(); s.set_instrument({"preset": "bass-5"}); s.close(); assert Session().view()["instrument"]["preset"] == "bass-5"
def test_octave_shift_override(session):
    v = session.open_path(STUDY); assert v["score"]["moments"][0]["notes"][0]["name"] == "E4"      # auto: guitar reads an octave down
    v = session.set_instrument({"octave_shift": 0}); assert v["score"]["moments"][0]["notes"][0]["name"] == "E5"
    v = session.set_instrument({"octave_shift": None}); assert v["score"]["moments"][0]["notes"][0]["name"] == "E4"
def test_changing_part_rereads_and_clears_pins(session, tmp_path):
    # two-part file: P1 "Melody" = E4 quarter, P2 "Bass" = E2 quarter (written an octave up, plain clefs)
    v = session.open_path(p); assert v["document"]["parts"] == ["Melody", "Bass"]; session.pin(0, 2, 5)
    v = session.set_instrument({"part": 1}); assert v["document"]["part"] == 1 and v["pins"] == {} and v["score"]["moments"][0]["notes"][0]["name"] == "E2"
    raises SessionError("This file has no part 5.") for {"part": 5}
def test_unreadable_file_keeps_previous_document(session, tmp_path):
    session.open_path(STUDY)
    for name, data in [("notes.musicxml", b"hello"), ("x.mxl", b"not a zip"), ("t.musicxml", b"<score-timewise/>")]:
        with pytest.raises(SessionError, match="Cannot open"): session.open_bytes(name, data)
    with pytest.raises(SessionError, match="not supported"): session.open_bytes("a.docx", b"x")
    with pytest.raises(SessionError, match="does not exist"): session.open_path(tmp_path / "gone.musicxml")
    assert session.view()["document"]["name"] == "study.musicxml"
def test_open_sample(session): assert session.open_sample()["document"]["name"] == "Sample study.musicxml"
def test_close_removes_work_dir(): s = Session(); d = s._work_dir; s.close(); assert not d.exists()
```

- [ ] **Step 2: Run `python -m pytest tests/test_musicxml_parts.py tests/app -v`. Expected: FAIL.**
- [ ] **Step 3: Implement `list_parts`, `to_plain_xml`, `viewmodel.py`, `session.py`.** Keep `session.py` to state and orchestration; view building stays in `viewmodel.py`.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.**
- [ ] **Step 5: Commit** `feat(app): session, pins and the JSON view`

---

### Task 4: Exports and project files

**Files:**
- Create: `src/tabapp/project.py`
- Modify: `src/tabapp/session.py`
- Test: `tests/app/test_project.py`, `tests/app/test_export.py`

**Interfaces:**
- Consumes: `Session` internals, `write_tab`, `ascii_tab`, `format_flags`, `InstrumentConfig`
- Produces:

```python
# project.py
PROJECT_SUFFIX = ".tabproj"
@dataclass(frozen=True)
class ProjectData:
    name: str                    # display name of the original file
    musicxml: str                # uncompressed MusicXML text
    instrument: InstrumentConfig
    part: int
    pins: dict[int, tuple[int, int]]
def save_project(dst: Path, data: ProjectData) -> None
def load_project(path: Path) -> ProjectData       # ValueError on anything that is not a version-1 project

# session.py (additions)
EXPORT_FORMATS = ("musicxml", "text", "project")
def export(self, fmt: str) -> tuple[str, bytes]   # (suggested file name, file content)
def export_to(self, fmt: str, dst: Path) -> None  # writes export(fmt)[1] to dst
```

Rules:
- Project file: UTF-8 JSON, indent 1, keys `format` (`"tabsolver-project"`), `version` (`1`), `name`, `musicxml`, `instrument` (`to_dict()`), `part`, `pins` (`{"<id>": [string, fret]}`). `load_project` raises `ValueError("not a Tab Solver project file.")` for bad JSON, a wrong `format`, or missing keys, and `ValueError("made by a newer version of Tab Solver.")` when `version > 1`.
- `Session.open_path` on `.tabproj`: load the project, write its `musicxml` to the work dir, open it as music with the project's instrument and part, then apply its pins through the same stale-pin filter as Task 3 (so a hand-edited project cannot crash the app). `document.kind` is `"project"`, `document.name` is the project's `name`. All-or-nothing as in Task 3.
- Suggested names, with `stem` = the document name without its last suffix: `musicxml` → `<stem>.tab.musicxml`; `text` → `<stem>.tab.txt`; `project` → `<stem>.tabproj`.
- `musicxml` content: `write_tab(source, tmp, solution, part=part)` then the bytes of `tmp`.
- `text` content, UTF-8: line 1 `<document name>`; line 2 `<instrument name>: <tuning_text>` plus `, capo <n>` when the capo is not 0; a blank line; `ascii_tab(score, solution, inst)`; a blank line; `format_flags(flags)`; a final newline.
- `export` with no document raises `SessionError("Open a piece first.")`; an unknown format raises `SessionError("Unknown export format: <fmt>")`. `export_to` turns `OSError` into `SessionError("Could not save <file name>: <reason>")`.

- [ ] **Step 1: Write the failing tests.** Required tests:

```python
# test_project.py
def test_round_trip(tmp_path): data = ProjectData("a.musicxml", "<score-partwise/>", InstrumentConfig(capo=2), 1, {3: (2, 5)}); save_project(p, data); assert load_project(p) == data
@pytest.mark.parametrize("text", ["nope", "[]", '{"format": "other", "version": 1}', '{"format": "tabsolver-project", "version": 1}'])
def test_rejects_non_projects(tmp_path, text): raises ValueError match "not a Tab Solver project"
def test_rejects_newer_version(tmp_path): raises ValueError match "newer version"

# test_export.py
def test_export_needs_a_document(session): raises SessionError "Open a piece first."
def test_export_musicxml(session, tmp_path):
    session.open_path(STUDY); name, data = session.export("musicxml"); assert name == "study.tab.musicxml"
    root = ET.fromstring(data); pitched = [n for n in root.iter("note") if n.find("pitch") is not None]
    assert len(pitched) == 16 and all(n.findtext("notations/technical/fret") is not None for n in pitched)
def test_export_text(session):
    session.open_path(STUDY); name, data = session.export("text"); lines = data.decode("utf-8").splitlines()
    assert name == "study.tab.txt" and lines[0] == "study.musicxml" and lines[1] == "guitar: E2 A2 D3 G3 B3 E4" and lines[3].startswith("E|")
    assert "bar 4, beat 3: cannot be played: F would have to be let go to play B" in lines
def test_text_header_shows_capo(session): set capo 2 first; lines[1] == "guitar: E2 A2 D3 G3 B3 E4, capo 2"
def test_project_round_trip_through_session(session, tmp_path):
    session.open_path(STUDY); session.set_instrument({"open_reach": 6}); session.pin(0, 2, 5)
    dst = tmp_path / "Canción (1).tabproj"; session.export_to("project", dst)
    other = Session(); v = other.open_path(dst)
    assert v["document"]["kind"] == "project" and v["document"]["name"] == "study.musicxml" and v["pins"] == {"0": [2, 5]} and v["instrument"]["open_reach"] == 6; other.close()
def test_project_with_stale_pin_opens(session, tmp_path):   # edit the saved JSON so pins = {"0": [1, 3], "999": [1, 0]}; open -> pins == {} and a "Removed 2 pins" notice
def test_export_names_keep_unicode(session): session.open_bytes("Canción (1).musicxml", STUDY.read_bytes()); assert session.export("text")[0] == "Canción (1).tab.txt" and session.export("project")[0] == "Canción (1).tabproj"
def test_unknown_format(session): raises SessionError match "Unknown export format: pdf"
def test_export_to_reports_os_errors(session, tmp_path): export_to("text", tmp_path / "no_such_dir" / "x.txt") raises SessionError match "Could not save x.txt"
```

- [ ] **Step 2: Run `python -m pytest tests/app -v`. Expected: FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.**
- [ ] **Step 5: Commit** `feat(app): exports and project files`

---

### Task 5: Scanning with Audiveris

**Files:**
- Create: `src/tabapp/scan.py`, `tests/app/fake_audiveris.py`
- Modify: `src/tabapp/session.py`
- Test: `tests/app/test_scan.py`, `tests/app/test_session_scan.py`

**Interfaces:**
- Consumes: `Session`, `Settings`
- Produces:

```python
# scan.py
AUDIVERIS_URL = "https://github.com/Audiveris/audiveris/releases/latest"
SCAN_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
class ScanError(Exception): ...
def find_audiveris(configured: str = "") -> Path | None
def audiveris_command(exe: Path, src: Path, out_dir: Path) -> list[str]
def run_scan(command: Sequence[str], out_dir: Path, *, timeout: float = 1800.0,
             on_output: Callable[[str], None] | None = None) -> list[Path]

# session.py (additions)
Session.__init__(..., scan_command: Callable[[Path, Path, Path], list[str]] = audiveris_command)
def scan_status(self) -> dict            # {"state", "message", "file"}; never consumes notices
def set_audiveris_path(self, path: str) -> dict
def original_path(self) -> Path | None   # the scanned source of the open document, if any
def wait_for_scan(self, timeout: float | None = None) -> None   # joins the scan thread; for tests and --selftest
```

Facts about Audiveris 5.11 (verified from its documentation; behaviour not verified by running it):
- Windows installer default: `C:\Program Files\Audiveris\Audiveris.exe`. It bundles its own Java.
- Headless transcription: `Audiveris.exe -batch -transcribe -export -output <dir> -- <input>`.
- Output is compressed MusicXML (`.mxl`), one file per movement, written below `<dir>` (directly or in a sub-folder named after the input; both layouts exist across versions). Exit codes are undocumented.
- Without OCR language data the text step is skipped; music is still transcribed.

Rules:
- `find_audiveris(configured)`: return the first existing file among: `configured` (when non-empty); `$AUDIVERIS_EXE`; `%ProgramFiles%\Audiveris\Audiveris.exe`; `%ProgramFiles(x86)%\Audiveris\Audiveris.exe`; `%LOCALAPPDATA%\Programs\Audiveris\Audiveris.exe`; `shutil.which("Audiveris")`. Unset environment variables are skipped. Otherwise `None`.
- `audiveris_command` returns `[str(exe), "-batch", "-transcribe", "-export", "-output", str(out_dir), "--", str(src)]`.
- `run_scan`: create `out_dir`; start the process with stdout and stderr merged, text mode, `errors="replace"`, `stdin=DEVNULL`, and on Windows `creationflags=subprocess.CREATE_NO_WINDOW`; pass each output line (stripped) to `on_output`; keep the last 20 lines. Success is judged by files, not by exit code: return every file under `out_dir` (recursive) with suffix `.mxl`, `.musicxml` or `.xml`, sorted by natural order of the relative path (so `mvt2` sorts before `mvt10`). Errors, all `ScanError`:
  - process cannot start: `The scanner could not be started: <os error>`
  - timeout (process is killed): `The scanner took too long and was stopped.`
  - no files: `The scanner did not find any music in this file.` followed, when there was output, by a newline and the last 20 lines.
- Session: `open_path` / `open_bytes` on a `SCAN_SUFFIXES` file starts a scan and returns the view at once.
  - Already scanning → `SessionError("A scan is already running.")`.
  - `find_audiveris(settings.audiveris_path)` is `None` → `SessionError("Scanning needs the free program Audiveris, which was not found on this computer. Install it, or choose its location in Scanner settings.")`.
  - Otherwise the source is copied to `work_dir/scan-<n>/input<suffix>`, state becomes `{"state": "running", "message": "Reading the page…", "file": <display name>}` and a daemon thread runs `run_scan(scan_command(exe, src, out_dir), out_dir, on_output=…)`. Each output line replaces `message`.
  - On success the thread opens the first result exactly as `open_path` would, with `document.kind == "scan"`, `document.name` = the scan's display name, `has_original` true and `original_path()` returning the copied source. State returns to `{"state": "idle", "message": "", "file": ""}`. With more than one result, `notices` gains `The scan contains <n> movements. Showing the first.`
  - On `ScanError`, or when the result cannot be opened, state becomes `{"state": "error", "message": <text>, "file": <display name>}` and the previous document stays open. The next successful open or scan start resets the state.
- The exported-name stem of a scan uses the scan's display name (`page.pdf` → `page.tab.musicxml`).
- `view()["scanner"]` is `{"path": settings.audiveris_path, "found": find_audiveris(...) is not None, "download_url": AUDIVERIS_URL}`.
- `set_audiveris_path(path)`: `""` clears it. A non-empty path that is not an existing file raises `SessionError("That file does not exist.")`. Saved to settings.
- `tests/app/fake_audiveris.py` is a stand-in engine run as `python fake_audiveris.py -output <dir> -- <input>`: it prints `fake: start` and `fake: done`; when the input's stem contains `fail` it exits 1 writing nothing; `empty` exits 0 writing nothing; `slow` sleeps 30 s first; `two` writes `<dir>/<stem>/<stem>.mvt1.mxl` and `.mvt2.mxl`; otherwise it writes `<dir>/<stem>/<stem>.mxl`. Every `.mxl` is a zip of `tests/fixtures/study.musicxml` with a `META-INF/container.xml`.

- [ ] **Step 1: Write the failing tests.** Required tests:

```python
# test_scan.py   (FAKE = [sys.executable, str(fake_audiveris.py)])
def cmd(src, out): return [*FAKE, "-output", str(out), "--", str(src)]
def test_command_shape(): assert audiveris_command(Path("A.exe"), Path("in.pdf"), Path("out")) == ["A.exe", "-batch", "-transcribe", "-export", "-output", "out", "--", "in.pdf"]
def test_find_prefers_configured(tmp_path, monkeypatch): exe = tmp_path / "Audiveris.exe"; exe.write_text(""); assert find_audiveris(str(exe)) == exe
def test_find_uses_env_then_program_files(tmp_path, monkeypatch):  # AUDIVERIS_EXE -> that file; unset it, ProgramFiles=tmp_path with Audiveris/Audiveris.exe -> that file
def test_find_none(tmp_path, monkeypatch):  # all four env vars point into empty tmp dirs, PATH empty -> None; a configured path that does not exist is skipped, not returned
def test_run_scan_returns_result_and_streams_output(tmp_path): lines = []; files = run_scan(cmd(tmp_path / "page.pdf", tmp_path / "o"), tmp_path / "o", on_output=lines.append); assert [f.name for f in files] == ["page.mxl"] and lines == ["fake: start", "fake: done"]
def test_run_scan_orders_movements(tmp_path): names == ["two.mvt1.mxl", "two.mvt2.mxl"]
@pytest.mark.parametrize("stem", ["fail", "empty"])
def test_no_music(tmp_path, stem): raises ScanError match "did not find any music"; message contains "fake: start"
def test_timeout(tmp_path): raises ScanError match "took too long" for stem "slow" with timeout=1; the test finishes in under 10 s
def test_cannot_start(tmp_path): raises ScanError match "could not be started" for [str(tmp_path / "nope.exe")]

# test_session_scan.py
# The session copies every scan source to ".../input<suffix>", so the fake engine cannot see the original name.
# Fixture `scanning` therefore builds the command from the name the test last uploaded:
#     mode = {"stem": "page"}
#     Session(settings=Settings(audiveris_path=sys.executable),
#             scan_command=lambda exe, src, out: [*FAKE, "-output", str(out), "--", mode["stem"] + src.suffix])
# and a helper `scan(name, data=b"x")` sets mode["stem"] = Path(name).stem, then calls open_bytes(name, data).
# `find_audiveris` is imported into session.py by name; patch `tabapp.session.find_audiveris` in test_missing_scanner.
def test_scan_opens_result(scanning): v = scanning.open_bytes("page.pdf", b"%PDF-"); assert v["scan"]["state"] == "running" and v["scan"]["file"] == "page.pdf"
    scanning.wait_for_scan(30); v = scanning.view()
    assert v["scan"] == {"state": "idle", "message": "", "file": ""} and v["document"] == {"name": "page.pdf", "kind": "scan", "parts": v["document"]["parts"], "part": 0, "has_original": True}
    assert v["score"]["stats"]["notes"] == 15 and scanning.original_path().read_bytes() == b"%PDF-" and scanning.export("text")[0] == "page.tab.txt"
def test_two_movements_notice(scanning): ... notices == ["The scan contains 2 movements. Showing the first."]
def test_failed_scan_keeps_previous_document(scanning): scanning.open_path(STUDY); scanning.open_bytes("fail.png", b"x"); scanning.wait_for_scan(30); v = scanning.view()
    assert v["scan"]["state"] == "error" and "did not find any music" in v["scan"]["message"] and v["document"]["name"] == "study.musicxml"
    scanning.open_path(STUDY); assert scanning.view()["scan"]["state"] == "idle"
def test_second_scan_is_refused_while_running(scanning): start a "slow" scan; raises SessionError "A scan is already running."   (the fixture kills the child on teardown)
def test_missing_scanner(session, monkeypatch): with find_audiveris patched to return None: raises SessionError match "Audiveris"; view()["scanner"]["found"] is False
def test_scan_status_does_not_consume_notices(scanning): after a two-movement scan, scan_status() twice, then view()["notices"] still has the movements notice
def test_set_audiveris_path(session, tmp_path): bad path -> SessionError "That file does not exist."; good path -> view()["scanner"] == {"path": str(exe), "found": True, "download_url": AUDIVERIS_URL}; Settings.load().audiveris_path == str(exe); "" clears
```

- [ ] **Step 2: Run `python -m pytest tests/app -v`. Expected: FAIL.**
- [ ] **Step 3: Implement.** `Session.close()` must kill a running scan process and join its thread before removing the work dir.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.**
- [ ] **Step 5: Commit** `feat(app): scan PDFs and images through Audiveris`

---

### Task 6: HTTP server and browser mode

**Files:**
- Create: `src/tabapp/server.py`, `src/tabapp/__main__.py`
- Test: `tests/app/test_server.py`, `tests/app/test_main.py`

**Interfaces:**
- Consumes: `Session`, `SessionError`, `web_dir`, `setup_logging`, `EXPORT_FORMATS`
- Produces:

```python
# server.py
class AppServer:
    url: str        # "http://127.0.0.1:<port>/"
    port: int
    token: str
    def start(self) -> None     # serves in a daemon thread
    def stop(self) -> None
def make_server(session: Session, *, port: int = 0, token: str | None = None) -> AppServer   # token default: secrets.token_urlsafe(24)

# __main__.py
def main(argv: Sequence[str] | None = None) -> int
```

Routes. JSON bodies and replies are UTF-8. Every reply has `Cache-Control: no-store`.

| Method and path | Body | Reply |
| --- | --- | --- |
| `GET /` | | `index.html` with every `{{TOKEN}}` replaced by the token |
| `GET /<file>` | | a file directly inside `web_dir()` with suffix `.html`, `.css`, `.js`, `.svg`, `.png` or `.ico`; anything else 404 |
| `GET /api/state` | | `session.view()` |
| `GET /api/scan` | | `session.scan_status()` |
| `POST /api/open?name=<file name>` | raw file bytes | `session.open_bytes(name, body)` |
| `POST /api/open-sample` | | `session.open_sample()` |
| `POST /api/instrument` | JSON object | `session.set_instrument(body)` |
| `POST /api/pin` | `{"note_id", "string", "fret"}` | `session.pin(...)` |
| `POST /api/unpin` | `{"note_id"}` | `session.unpin(...)` |
| `POST /api/clear-pins` | | `session.clear_pins()` |
| `POST /api/scanner` | `{"path"}` | `session.set_audiveris_path(path)` |
| `GET /api/export?format=<fmt>&token=<token>` | | the file, `Content-Disposition: attachment` with an RFC 5987 `filename*=UTF-8''…` |
| `GET /api/original?token=<token>` | | the scanned source inline, with its content type; 404 when there is none |

Errors are `{"error": "<message>"}`:
- 403 `Forbidden` — missing/wrong token or a `Host` header that is not `127.0.0.1:<port>` or `localhost:<port>`. Checked before anything else on `/api/` routes.
- 400 — `SessionError` (its message), a body that is not the JSON the route needs (`Bad request.`), a missing `name`, or integer fields that are not integers.
- 404 `Not found.`; 405 for a known path with the wrong method; 413 `That file is too large.` when `Content-Length` exceeds 100 MB (the body is not read).
- 500 `Something went wrong. Details are in the log.` for any other exception, which is logged with its traceback.

The handler's `log_message` writes to the `tabapp` logger at DEBUG instead of stderr (stderr is `None` in the windowed exe).

`main()` for this task:

```
python -m tabapp [FILE] [--browser] [--port N] [--no-open] [--debug]
```

It calls `setup_logging(debug)`, creates the `Session`, opens `FILE` when given (a failure is printed and logged, the app still starts), starts the server and prints `Tab Solver is running at <url>`. Until Task 8 adds the window, both with and without `--browser` it then opens the URL in the default browser (unless `--no-open`) and blocks until Ctrl+C, then stops the server, closes the session and returns 0. Split it so tests can drive it: `main` builds everything through a helper `start_app(args) -> tuple[Session, AppServer]`.

- [ ] **Step 1: Write the failing tests.** `tests/app/test_server.py` uses a fixture that starts `make_server(Session())` on port 0 and a small `call(method, path, body=None, token=..., headers=...)` helper built on `urllib.request`. Required tests:

```python
def test_index_carries_token(srv): body of GET / contains srv.token and not "{{TOKEN}}"     # uses the real web dir; Step 3 puts the token meta tag into index.html
def test_static_files_and_traversal(srv): GET /style.css is 200 or 404 depending on the file existing; GET /../settings.py, /%2e%2e/session.py and /api.py are 404; GET /index.html works
def test_api_needs_token(srv): GET /api/state without header -> 403 {"error": "Forbidden"}; with wrong token -> 403; with token -> 200
def test_api_rejects_foreign_host(srv): header Host: evil.example -> 403
def test_state_open_pin_flow(srv):
    v = call("POST", "/api/open-sample"); assert v["document"]["name"] == "Sample study.musicxml"
    v = call("POST", "/api/pin", {"note_id": 0, "string": 2, "fret": 5}); assert v["pins"] == {"0": [2, 5]}
    v = call("POST", "/api/unpin", {"note_id": 0}); assert v["pins"] == {}
    v = call("POST", "/api/instrument", {"capo": 2}); assert v["instrument"]["capo"] == 2
    v = call("POST", "/api/clear-pins"); assert v["pins"] == {}
def test_upload_with_unicode_name(srv): POST /api/open?name=Canci%C3%B3n%20(1).musicxml with the study bytes -> document name "Canción (1).musicxml"
def test_bad_upload_returns_400(srv): POST /api/open?name=x.musicxml body b"hello" -> 400 and error starts "Cannot open x.musicxml"; POST /api/open without name -> 400
def test_session_error_is_400(srv): POST /api/pin {"note_id": 0, "string": 1, "fret": 0} with nothing open -> 400 {"error": "Open a piece first."}
def test_bad_json_is_400(srv): POST /api/pin with body b"{" -> 400; {"note_id": "0", "string": 1, "fret": 0} -> 400
def test_export_download(srv): open sample; GET /api/export?format=text&token=… -> 200, Content-Disposition contains "attachment" and "Sample%20study.tab.txt", body starts with "Sample study.musicxml"; without token -> 403; format=pdf -> 400
def test_original_404_without_scan(srv): GET /api/original?token=… -> 404
def test_unknown_route_and_method(srv): GET /api/nope -> 404; GET /api/pin -> 405
def test_too_large(srv): POST /api/open?name=a.musicxml with header Content-Length: 200000000 and a tiny body -> 413
def test_unexpected_error_is_500_and_logged(srv, monkeypatch, caplog): monkeypatch session.view to raise RuntimeError("kaboom") -> 500 with the fixed message; "kaboom" appears in caplog
def test_scan_route(srv): GET /api/scan -> {"state": "idle", "message": "", "file": ""}

# test_main.py
def test_start_app_opens_file_and_serves(tmp_path): session, server = start_app(parse_args([str(STUDY), "--no-open"])); GET server.url is 200; session.view()["document"]["name"] == "study.musicxml"; stop/close
def test_start_app_survives_bad_file(tmp_path, capsys): start_app with a missing file returns normally; "Cannot open" in captured output
```

- [ ] **Step 2: Run `python -m pytest tests/app -v`. Expected: FAIL.**
- [ ] **Step 3: Implement.** Use `http.server.ThreadingHTTPServer` and one `BaseHTTPRequestHandler` subclass with a route table (dict of `(method, path)` → function), so adding a command is one line plus one function. Replace the placeholder `index.html` with one that contains `<meta name="app-token" content="{{TOKEN}}">`.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.**
- [ ] **Step 5: Commit** `feat(app): local HTTP server and browser mode`

---

### Task 7: The page

**Files:**
- Create/replace: `src/tabapp/web/index.html`, `style.css`, `api.js`, `tabview.js`, `app.js`
- Test: `tests/app/test_web_assets.py`

**Interfaces:**
- Consumes: the routes of Task 6 and the view of Tasks 3–5. Optional bridge (Task 8): `window.pywebview.api.open_dialog()`, `.save_dialog(fmt)`, `.choose_scanner()`, `.open_external(url)`; each returns a Promise. The page must work fully when `window.pywebview` is absent.
- Produces: element ids that Task 8's manual check and the docs rely on: `#open-button`, `#sample-button`, `#export-menu`, `#instrument-form`, `#tab`, `#flags`, `#status`, `#scan-overlay`, `#note-popover`, `#original-panel`.

Module responsibilities:
- `api.js` — `getState()`, `post(path, body)`, `uploadFile(file)`, `exportUrl(fmt)`, `originalUrl()`, `scanStatus()`, and `bridge()` (returns `window.pywebview.api` or `null`). Reads the token from `<meta name="app-token">`. Throws `Error(message)` using the server's `error` text.
- `tabview.js` — `renderTab(container, scoreView, {width, onNoteClick, selectedNoteId})`: builds the SVG and returns nothing. Pure drawing: no fetches, no global state.
- `app.js` — holds the latest view, wires controls, calls `render()` after every command.

What the page shows:
1. **Header bar:** app name; `Open…`; `Export ▾` (MusicXML with tab / Text tab / Project file), disabled without a document; the document name; a busy indicator while a command is in flight.
2. **Instrument panel (left):** preset select (the presets plus `Custom tuning`); tuning text box (enabled for custom only); number inputs for frets, capo, hand reach (open), hand reach (barre); octave select (`Auto`, `+1`, `As written`, `-1`, `-2`); part select (shown only when the document has more than one part); a `Clear all pins (n)` button shown when n > 0; `Scanner…` link opening a small dialog with the Audiveris status (`found`/`not found`), its path, a `Choose…` button (bridge only), a text box + `Save` (always), and a `Get Audiveris` link (`download_url`; uses `open_external` when the bridge exists, otherwise `target="_blank" rel="noopener"`). Each control change sends `POST /api/instrument` with only the changed field. Number inputs commit on change/Enter, not on every keystroke.
3. **Tab (centre):** systems of measures wrapped to the container width, redrawn on resize. Each system: one horizontal line per string, string 1 on top, the string label at the left, bar lines, the measure number above the first moment of each measure. Each moment is a column; column x is proportional to onset within the measure with a minimum gap so fret numbers never overlap (two-digit frets included). A placed note is its fret number on its string line, drawn over a background-coloured halo so the line does not strike through it. A pinned note is drawn in the accent colour with a small pin dot. An unplaced note is drawn above the top line of its column as its note name with a strike mark, in the danger colour. A column whose moment has flag `unplayable` gets a danger-tinted band, `close_call` a warning-tinted underline mark. Grace-note columns are narrower and their numbers smaller. Every fret number is a focusable button (`role="button"`, `tabindex="0"`, `aria-label` like `E4, string 1 fret 0`) with a `<title>` tooltip `E4 · string 1 fret 0 · finger 0`.
4. **Note popover:** click or Enter on a placed note opens `#note-popover` anchored to it: the note name, bar and beat, then one row per alternative (`String 2, fret 5` and `+0.2`), the current one marked. Clicking a row sends `POST /api/pin`. When the note is pinned there is an `Unpin` button. Escape or a click outside closes it. Unplaced notes open the popover too, showing the reason from the matching flag.
5. **Flags panel (right):** counts (`1 cannot be played`, `3 close calls`), then one row per flag: `Bar 4, beat 3` and the message; unplayable rows first as delivered. Clicking a row scrolls its moment into view and flashes the column. `hints` render as a callout at the top of this panel. With no flags: `No problems found.`
6. **Original panel:** for `document.has_original`, a `Show scan` toggle that opens `#original-panel` beside the tab with the source (`<img>` for images, `<iframe>` for PDF) from `originalUrl()`.
7. **Empty state (no document):** a centred card: one sentence on what the app does, `Open a file…`, `Open the sample piece`, the accepted file types, and a drop target (dropping a file anywhere on the window opens it).
8. **Scan overlay:** while `scan.state == "running"` a non-blocking banner `Scanning <file>…` with the latest `message`; the page polls `GET /api/scan` every second and fetches the full state when it leaves `running`. `scan.state == "error"` shows the message in a dismissible error panel with preformatted text.
9. **Notices and errors:** `notices` appear as toasts that fade after 6 s; errors from commands appear as toasts that stay until dismissed. `#status` (footer) shows `15 notes · 15 placed · cost 12.3` and the instrument summary.

Opening files: with the bridge, `Open…` calls `bridge().open_dialog()`; the result is a view, `null` (cancelled) or `{error}`. Without it, `Open…` clicks a hidden `<input type="file" accept=".musicxml,.xml,.mxl,.tabproj,.pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp">` and uploads. Export: with the bridge, `save_dialog(fmt)` → `{saved}` (toast `Saved <path>`), `{cancelled}` or `{error}`; without it, navigate a hidden `<a download>` to `exportUrl(fmt)`.

Look and feel: system font stack; light and dark themes via `prefers-color-scheme` using CSS custom properties defined once on `:root`; tab numbers in a monospace stack; a calm neutral palette with one accent colour; visible keyboard focus rings; layout works from 900 px to 2560 px wide (side panels collapse to toggles under 1100 px); no layout shift when the busy indicator appears.

- [ ] **Step 1: Write the failing test** `tests/app/test_web_assets.py`:

```python
def test_page_files_exist(): all five files exist in web_dir()
def test_index_has_token_meta_and_required_ids(): text has '<meta name="app-token" content="{{TOKEN}}">' and each id listed under Produces as id="…"
def test_no_external_resources(): across all files in web_dir(), every match of r"https?://[^\s\"'<>)]+" starts with "http://www.w3.org/" (XML namespaces only; the Audiveris link comes from the view, never from the page source)
def test_scripts_are_modules(): index.html loads app.js with type="module"; app.js imports ./api.js and ./tabview.js
```

- [ ] **Step 2: Run it. Expected: FAIL.**
- [ ] **Step 3: Build the page.** Start the app with `python -m tabapp --browser --no-open --port 8765` and exercise it in a browser against the sample piece while building.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.** Then walk this checklist in the browser and record each result in the report: open sample; tab draws with 6 lines and 4 bars; flagged column in bar 4 is tinted; click the first note → popover lists 2+ alternatives; pick string 2 fret 5 → note redraws pinned and `Clear all pins (1)` appears; unpin; change capo to 2 → labels change; choose `bass-4` → 4 lines and a range hint; switch back to guitar; export text downloads; resize to 900 px wide → no horizontal page scrollbar; dark theme renders legibly; keyboard: Tab reaches a fret number and Enter opens the popover.
- [ ] **Step 5: Commit** `feat(app): the page — tab view, pins, flags and settings`

---

### Task 8: Native window

**Files:**
- Create: `src/tabapp/desktop.py`
- Modify: `src/tabapp/__main__.py`
- Test: `tests/app/test_desktop.py`

**Interfaces:**
- Consumes: `Session`, `AppServer`, `EXPORT_FORMATS`, `SCAN_SUFFIXES`, `PROJECT_SUFFIX`, `AUDIVERIS_URL`
- Produces:

```python
class Bridge:
    def __init__(self, session: Session, window_getter: Callable[[], object]) -> None
    def open_dialog(self) -> dict | None       # view, None when cancelled, or {"error": msg}
    def save_dialog(self, fmt: str) -> dict    # {"saved": path} | {"cancelled": True} | {"error": msg}
    def choose_scanner(self) -> dict | None    # view, None when cancelled, or {"error": msg}
    def open_external(self, url: str) -> bool  # True only for AUDIVERIS_URL
def webview_available() -> bool
def run_desktop(session: Session, server: AppServer, *, debug: bool = False) -> None
```

Facts about pywebview 6.2 (from its documentation):
- `webview.create_window(title, url, js_api=obj, width=…, height=…, min_size=(w, h))`, then `webview.start(debug=…)`, which blocks until the last window closes and must run on the main thread.
- JS reaches `obj`'s public methods as `window.pywebview.api.<name>(…)`, each returning a Promise; `window` dispatches `pywebviewready` when the bridge exists.
- `window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False, file_types=(…))` and `(webview.FileDialog.SAVE, save_filename=…, file_types=(…))` return a tuple/list of paths (SAVE may return a single string) or `None` when cancelled. `file_types` entries look like `"Music files (*.musicxml;*.xml;*.mxl)"`. Older constants `webview.OPEN_DIALOG` / `SAVE_DIALOG` exist in 5.x; use `FileDialog` when present, else the old names.
- `window.events.closed += callback`.

Rules:
- `Bridge` never raises into JavaScript: every method catches `SessionError` → `{"error": message}` and any other exception → logs it and returns `{"error": "Something went wrong. Details are in the log."}`.
- `open_dialog` file types, in order: `Music and scans (*.musicxml;*.xml;*.mxl;*.tabproj;*.pdf;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp)`, `All files (*.*)`. It passes the first chosen path to `session.open_path`.
- `save_dialog(fmt)` asks `session.export(fmt)` for the suggested name first (so "Open a piece first." surfaces before a dialog appears), shows a save dialog with that name, then `session.export_to(fmt, path)`. The dialog result may be a string, a tuple or a list.
- `choose_scanner` file types: `Audiveris (Audiveris.exe;*.exe)`, `All files (*.*)`; result goes to `session.set_audiveris_path`.
- `open_external` opens the URL with `webbrowser.open` and returns True only when `url == AUDIVERIS_URL`; any other URL is refused and returns False.
- `Bridge` keeps `session` and the window getter in attributes whose names start with `_` (pywebview exposes public attributes to JavaScript).
- `webview_available()` is True when `import webview` succeeds.
- `run_desktop` creates the window titled `Tab Solver`, 1280×820, min size 900×600, pointing at `server.url`, with a `Bridge`, and calls `webview.start(debug=debug)`.
- `main()` now: without `--browser`, when `webview_available()`, call `run_desktop` and, when it returns, stop the server and close the session. Otherwise (flag given, or pywebview missing — then print `pywebview is not installed; opening in your browser instead.`) behave as in Task 6. Under a windowed build `sys.stdout`/`sys.stderr` may be `None`: at the top of `main`, replace a `None` stream with `open(os.devnull, "w")`.

- [ ] **Step 1: Write the failing tests** using a `FakeWindow` whose `create_file_dialog(kind, **kw)` records its arguments and returns a preset value:

```python
def test_open_dialog_opens_chosen_file(session): window returns (str(STUDY),); v = Bridge(session, lambda: window).open_dialog(); assert v["document"]["name"] == "study.musicxml"; the recorded file_types[0] starts with "Music and scans ("
def test_open_dialog_cancelled(session): window returns None -> None
def test_open_dialog_reports_errors(session, tmp_path): window returns a .docx path -> {"error": "Cannot open …not supported."}
def test_save_dialog_writes_file(session, tmp_path): open study; window returns str(tmp_path / "out.txt") (a plain string); result == {"saved": str(tmp_path / "out.txt")}; file starts with "study.musicxml"; recorded save_filename == "study.tab.txt"
def test_save_dialog_accepts_tuple_result(session, tmp_path): same with a 1-tuple
def test_save_dialog_cancelled(session): open study; window returns None -> {"cancelled": True}
def test_save_dialog_without_document(session): {"error": "Open a piece first."} and the window was never asked
def test_choose_scanner(session, tmp_path): window returns a real file -> view with scanner.found True
def test_open_external_only_allows_audiveris(session, monkeypatch): webbrowser.open patched; AUDIVERIS_URL -> True and opened once; "https://example.com" -> False and not opened
def test_unexpected_error_is_contained(session, monkeypatch, caplog): session.open_path patched to raise RuntimeError("kaboom") -> {"error": "Something went wrong. Details are in the log."}; "kaboom" in caplog
def test_bridge_exposes_only_its_four_methods(session): public (non-underscore) attribute names of a Bridge instance == {"open_dialog", "save_dialog", "choose_scanner", "open_external"}
def test_main_falls_back_without_webview(monkeypatch, capsys): webview_available patched False, the blocking serve loop patched to return at once, main(["--no-open"]) == 0 and the fallback line is printed
def test_main_tolerates_missing_stdout(monkeypatch): sys.stdout = sys.stderr = None, same patches, main(["--no-open", "--browser"]) == 0
```

- [ ] **Step 2: Run `python -m pytest tests/app/test_desktop.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement.** `import webview` appears only inside `webview_available` and `run_desktop`.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.** Then `python -m pip install "pywebview>=6"` and run `python -m tabapp`: confirm in the report that a native window titled "Tab Solver" opens showing the page (state what you observed; if no display is available to you, say so plainly).
- [ ] **Step 5: Commit** `feat(app): native window and file dialogs`

---

### Task 9: Windows build

**Files:**
- Create: `packaging/launcher.py`, `packaging/TabSolver.spec`, `packaging/build.ps1`, `packaging/make_icon.py`, `packaging/icon.ico`
- Modify: `src/tabapp/__main__.py`
- Test: `tests/app/test_selftest.py`

**Interfaces:**
- Consumes: `main`, `Session`, `make_server`
- Produces: `--selftest OUT` flag; `dist/TabSolver/TabSolver.exe`.

Rules:
- `python -m tabapp --selftest OUT` opens no window and no browser. It creates a `Session`, opens the sample, starts the server, fetches `/` and `/api/state` over HTTP with the token, exports all three formats in memory, then writes JSON to `OUT`: `{"ok": true, "version": "0.1.0", "notes": 15, "placed": 15, "flags": <count>, "page_bytes": <len>, "frozen": <bool>, "webview": <webview_available()>}` and returns 0. On any exception it writes `{"ok": false, "error": "<repr>"}` and returns 1.
- `packaging/launcher.py`: calls `multiprocessing.freeze_support()`, then `sys.exit(main())`.
- `packaging/make_icon.py`: standard library only; writes `icon.ico` containing 16, 32, 48 and 256 px PNG-encoded images of a simple mark (six horizontal lines with a filled circle), deterministic output. Commit the generated `icon.ico`.
- `packaging/TabSolver.spec`: onedir, `console=False`, name `TabSolver`, icon, `pathex=["../src"]`, `datas=[("../src/tabapp/web", "tabapp/web"), ("../src/tabapp/samples", "tabapp/samples")]`, excludes for the GUI stacks pywebview can pull in but Windows does not use (`PyQt5`, `PyQt6`, `PySide2`, `PySide6`, `gi`, `cefpython3`, `tkinter`). Add hidden imports/collects only if the built exe's self-test shows they are needed, and say which in the report.
- `packaging/build.ps1`: stops on error; installs `pywebview>=6` and `pyinstaller>=6` with pip when missing; runs `python -m PyInstaller packaging/TabSolver.spec --noconfirm --distpath dist --workpath build`; then runs `dist\TabSolver\TabSolver.exe --selftest <temp file>`, waits for it, prints the JSON, and fails unless `ok`, `frozen` and `webview` are all true.

- [ ] **Step 1: Write the failing test** `tests/app/test_selftest.py`: `main(["--selftest", str(out)]) == 0`; the JSON has `ok` true, `notes == placed == 15`, `page_bytes > 500`, `frozen` false. A second test patches `Session.open_sample` to raise and asserts return 1 and `ok` false.
- [ ] **Step 2: Run it. Expected: FAIL.**
- [ ] **Step 3: Implement `--selftest`, the launcher, icon script, spec and build script.**
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.** Then run `powershell -ExecutionPolicy Bypass -File packaging/build.ps1`. Expected: it ends by printing self-test JSON with `"ok": true, "frozen": true, "webview": true`. Record the exe size and the JSON in the report.
- [ ] **Step 5: Commit** `build: PyInstaller packaging and self-test` (do not commit `build/` or `dist/`).

---

### Task 10: Documentation

**Files:**
- Create/replace: `README.md`, `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/SOLVER.md`, `docs/API.md`, `docs/DEVELOPMENT.md`, `docs/TROUBLESHOOTING.md`, `docs/DECISIONS.md`
- Test: `tests/test_docs.py`

**Interfaces:**
- Consumes: the finished code. Every statement must be checked against the code, not against this plan.

Content:
- `README.md` (for the player): what it does; installing and starting `TabSolver.exe`; opening a file; reading the tab and the flags; pinning; instruments, capo and how to measure the two reach numbers; scanning and installing Audiveris; exporting; where settings and logs live; running from source; the `tab-solver` command line with one real run on the sample; licence line `To be decided`.
- `docs/ARCHITECTURE.md`: the module map of both packages with one paragraph each; a walk through one command from click to redraw (file and function names); the threading model (server threads, scan thread, the session lock, the window on the main thread); the data flow of a scan; where state lives.
- `docs/SOLVER.md`: moments, shapes and the eight validity rules, the cost formula with every weight, the forward pass with segments and dropped notes, alternatives and close calls, the grouping speed-up and why it is exact, known simplifications (index-finger barres only, open strings reset hand position, onsets only), how to tune weights.
- `docs/API.md`: every HTTP route with an example request and reply; the complete view with every key; the bridge methods; the project file format.
- `docs/DEVELOPMENT.md`: setup; running tests; running in browser mode and with `--debug`; building the exe; a "how do I…" section with step lists naming the exact files to touch for: add an instrument preset, add a setting to the instrument panel, add an API command, add an export format, change how the tab is drawn, support another scan engine, change a solver weight or rule; the testing conventions; the manual UI checklist from Task 7.
- `docs/TROUBLESHOOTING.md`: symptom → cause → fix for at least: window does not open / WebView2; Audiveris not found; scan finds no music; everything flagged out of range; a pin vanished; exe blocked by antivirus or SmartScreen; where the log is and how to read it.
- `docs/DECISIONS.md`: dated list of design decisions and plan rulings with reasons and what it would cost to reverse each; the list of things deliberately left out.
- `CLAUDE.md`: under 60 lines; the commands, the layout, the rules that must not be broken (the Global Constraints of both plans in short form), and pointers into `docs/`.

- [ ] **Step 1: Write the test** `tests/test_docs.py`: every listed file exists and is non-empty; every relative Markdown link in them resolves to an existing file; every backticked path that starts with `src/`, `tests/`, `docs/` or `packaging/` exists; `docs/API.md` mentions every route path registered in `server.py`'s route table and every key of `Session().view()`.
- [ ] **Step 2: Run it. Expected: FAIL.**
- [ ] **Step 3: Write the documents.** Run the real commands whose output you quote.
- [ ] **Step 4: Run `python -m pytest`. Expected: PASS.**
- [ ] **Step 5: Commit** `docs: user guide, architecture, API and maintenance notes`

---

## Notes for the executor

- There was no earlier written spec for the app; the design file named above was written together with this plan from the owner's four answers. Where this plan and the design disagree, the design wins.
- Audiveris is not installed on the build machine. Task 5 is tested against a stand-in engine. A real scan must be tried by hand once Audiveris is installed; `docs/TROUBLESHOOTING.md` says how.
- Solver weights are still first guesses (see the solver plan's notes). Tuning them is out of scope; `docs/SOLVER.md` explains how.
