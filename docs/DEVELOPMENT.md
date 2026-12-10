# Development guide

How to set up, run, test and build Tab Solver, and step-by-step recipes for common changes.
Read [ARCHITECTURE.md](ARCHITECTURE.md) first for the module map.

## Setup

Windows 11, Python 3.10 or newer (built and tested with 3.12), from the repo root.

Either install the packages once in editable mode (adds the `tab-solver` and
`tab-solver-app` commands and pulls in pywebview and pytest):

```
python -m pip install -e ".[app,dev]"
```

or put `src` on the path in each shell instead of installing:

```
PYTHONPATH=src python -m tabapp
```

(Git Bash), or in PowerShell:

```
$env:PYTHONPATH = "src"
python -m tabapp
```

| Command | Works after `pip install -e` | Works with `PYTHONPATH=src` |
| --- | --- | --- |
| `python -m pytest` | yes | yes (pytest adds `src` and `tests` itself, see `pyproject.toml`) |
| `python -m tabapp` | yes | yes |
| `python -m tabsolver.cli` | yes | yes |
| `tab-solver` | yes | no (the script exists only after installing) |

Without pywebview the app still runs; it opens in your browser instead of a window.

Other optional tools: `pyinstaller` (build only, installed by the build script), Node.js
(only to syntax-check the JavaScript in `tests/app/test_web_assets.py`; skipped without it),
Audiveris 5.x and homr 0.7.x (scanning; the normal tests use stand-ins,
`tests/app/fake_audiveris.py` and `tests/app/fake_homr.py`; homr's install commands are in
the README),
MuseScore Studio 4 (**Edit in MuseScore**; the normal tests use `tests/app/fake_musescore.py`).

## Running the tests

```
python -m pytest
```

About 1570 tests, about 2 minutes. No network, no Audiveris, no homr, no pywebview, no display needed.
Run it before and after every change. Useful variants:

```
python -m pytest tests/test_solver.py -q
python -m pytest -k pin -q
python -m pytest --durations=15
python -m pytest -m realscan -v
python -m pytest -m realhomr -v
python -m pytest -m realmusescore -v
```

On GitHub the whole suite runs on every push to `main` and on every pull request
(`.github/workflows/tests.yml`: Windows, Python 3.10 and 3.12, with nothing installed but
pytest).

The last three commands above run the opt-in tests. `tests/app/test_scan_real.py` scans
`tests/fixtures/scan_page.png` with the real Audiveris (about 15 s; skipped when Audiveris is
not installed) and `tests/app/test_homr_real.py` with the real homr (about 10 s; skipped when
homr is not installed). `tests/app/test_musescore_real.py` converts the study to `.mscz` and back with
the real MuseScore and checks the 15 pitches (about 15 s; it never opens MuseScore's window;
skipped when MuseScore is not found). The default run deselects all three (`addopts` in
`pyproject.toml`).

## Running the app from source

```
python -m tabapp
python -m tabapp tests/fixtures/study.musicxml
python -m tabapp --browser --port 8765 --no-open --debug
```

Browser mode prints `Tab Solver is running at http://127.0.0.1:<port>/` and opens your
browser unless `--no-open`; stop it with Ctrl+C. The window and the browser show the same
page; only the window has the bridge (native dialogs, choosing the scanner location).

`--debug` sets the log to DEBUG (every HTTP request is logged, without query strings) and
turns on pywebview's developer tools in the window (right-click → Inspect).

`.claude/launch.json` holds a preview configuration named `tab-solver-browser` that starts
the app in browser mode on port 8765 with `--no-open`, for tools that drive a preview
browser.

### `python -m tabapp` options

| Option | Meaning |
| --- | --- |
| `FILE` | Optional. A piece to open at start (MusicXML, `.tabproj` or a scan). A file that fails to open is reported and the app starts anyway |
| `--browser` | Show the page in the default browser instead of the native window |
| `--port` | Port to listen on (default: any free one). A taken port prints "Port N is already in use." and exits 1 |
| `--no-open` | In browser mode, do not open the browser (print the address only) |
| `--debug` | Debug detail in the log; developer tools in the window |
| `--selftest` | `--selftest OUT`: no window; open the sample, fetch the page and `/api/state` through the real server, build all three exports, write JSON to OUT; exit 0 when ok |
| `--window-selftest` | `--window-selftest OUT`: open the real window, check its title, the `#tab` element, the four bridge methods, a JavaScript → Python round trip, and that clicking "Try the sample piece" draws fret numbers; write JSON to OUT; close the window. 30 s limit |

Real `--selftest` run from source:

```
PYTHONPATH=src python -m tabapp --selftest "$TEMP/selftest.json"
```

prints (and writes to the file):

```
{"ok": true, "version": "0.1.0", "notes": 15, "placed": 15, "flags": 2, "page_bytes": 10141, "frozen": false, "webview": true}
```

## Building TabSolver.exe

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

`packaging/build.ps1`:

1. installs pywebview and PyInstaller if missing;
2. deletes only `dist\TabSolver\` and runs PyInstaller with `packaging/TabSolver.spec`,
   using a work folder in `%LOCALAPPDATA%\TabSolver-build\work` (outside OneDrive, which
   locks and syncs build files);
3. copies `LICENSE` to `dist\TabSolver\LICENSE.txt` and writes
   `dist\TabSolver\THIRD-PARTY-NOTICES.txt` with `packaging/third_party_notices.py`: Python
   and every installed package PyInstaller put into this build (read from its `PYZ-00.toc`
   and `COLLECT-00.toc`), each with its licence text. WHY at build time: those licences ask
   that their notice travels with every copy, and the list changes with the dependencies;
4. runs `TabSolver.exe --selftest OUT <sample>` (limit 120 s) and requires `ok`, `frozen`
   and `webview` all true; then `--window-selftest OUT` (limit 180 s) and requires `ok`.
   A self-test that hangs is killed with `taskkill`.

Output: `dist\TabSolver\TabSolver.exe` (about 4.5 MB) plus its support folder (about 23 MB in
total). Ship the whole `dist\TabSolver` folder, licence files included. The exe is one-folder and windowed (no
console), without UPX. Version info comes from `tabapp.__version__`; the icon is
`packaging/icon.ico` (regenerate with `python packaging/make_icon.py`).

To release a new version: change `__version__` in `src/tabapp/__init__.py` and `version` in
`pyproject.toml` together, then build.

## Testing conventions

- Tests mirror modules: `test_<module>.py` in `tests/` for `tabsolver`, in `tests/app/` for
  `tabapp`. Base names must be unique across the whole `tests/` tree (there are no
  `__init__.py` files).
- Shared builders: `tests/helpers.py` (`note`, `seq`, `xml_note` (with optional `type_`,
  `dots`, `stem`, `accidental`, `staff`), `xml_rest`, `xml_score`, `mxl_bytes`,
  `TWO_PART_SCORE`). Import as `from helpers import ...`.
- Fixtures: `tests/fixtures/study.musicxml` (the sample piece: a chord, a tie, a grace note
  and an impossible bar), `tests/fixtures/scan_page.png` (one synthetic staff for the real
  scan test; generator `tests/fixtures/make_scan_page.py`, needs Pillow).
- `tests/app/conftest.py` applies to every app test: `TABSOLVER_HOME` and the temp folder
  point into `tmp_path`, and no test can open a real window. Tests never write outside
  `tmp_path`.
- Scans are tested with `tests/app/fake_audiveris.py` (behaviour chosen by the input file
  name: `fail`, `empty`, `slow`, `two`, `preview` for the salvage run, `nostaff`, `curved…` for
  the second reading of a page that bends, `lost` for a bar Audiveris drops), passed
  as `Session(scan_command=..., scan_export_command=...)`, and with `tests/app/fake_homr.py`
  (`--mode` names containing `nohomr` fail, `homrslow` sleep), passed as
  `Session(scan_homr_command=...)`. A program is "installed" for a test by pointing
  `Settings(audiveris_path=..., homr_path=...)` at any existing file (`sys.executable`).
  WHY the `_no_real_homr` safety net in `tests/app/conftest.py`: a homr installed on the
  developer's computer would otherwise read every test picture before the fake Audiveris.
- The MuseScore hand-off is tested with `tests/app/fake_musescore.py`, passed as
  `Session(musescore_convert_command=..., musescore_open_command=...)` with
  `Settings(musescore_path=sys.executable)` so it counts as found. `python fake_musescore.py
  -o out.mscz in.musicxml` stores the MusicXML in a small zip; `-o out.musicxml in.mscz`
  writes it back; a test "saves in MuseScore" by rewriting the zip and moving its
  modification time forward (`save_in_musescore` in `tests/app/test_session_external.py`).
  Without `-o` the fake is MuseScore's window and sleeps until killed: tests wrap
  `tabapp.musescore.launch` to collect those processes and kill them at the end (the app
  itself never does). Failing or slow conversions use a plain `python -c` command.
- The solver's grouped passes are checked against a plain all-pairs search in
  `tests/test_solver_oracle.py`; `tests/test_solver_speed.py` is a speed guard (4 s).
- The page has no JavaScript test runner. `tests/app/test_web_assets.py` checks the files
  statically (every id the scripts use exists once, no external URLs, no `innerHTML`, no
  inline scripts, modules parse under Node). Behaviour is checked by hand (checklist below)
  and by `--window-selftest`.
- Windows: close files, sessions (`s.close()`) and servers (`server.stop()`) in tests so
  `tmp_path` can be deleted; always pass `encoding="utf-8"`.
- `tests/test_docs.py` keeps these documents honest: links, backticked paths, routes and
  view keys in [API.md](API.md), command lines, and the option table above.

## How do I…

Every recipe below was checked against the code. After each: `python -m pytest`.

### …add an instrument preset

1. `src/tabsolver/instrument.py`: add a line to `PRESETS`, e.g.
   `_preset("baritone", "B1 E2 A2 D3 F#3 B3", 22, 5, 4)` (tuning lowest string first,
   frets, open reach, barre reach). `_preset` gives `written_octave_shift=-1` (written an
   octave above sounding, like guitar); for an instrument written at pitch use
   `dataclasses.replace(_preset(...), written_octave_shift=0)`.
2. `src/tabapp/instrument_config.py`: add its picker label to `PRESET_LABELS`.
3. Tests: `tests/test_instrument.py` (`test_presets`: a `positions` check), and update the
   exact label dict in `test_preset_labels_are_for_people` in
   `tests/app/test_instrument_config.py`.
4. The command line help, the view's `presets` list and the page's picker pick it up
   automatically. Add a row to the preset table in `README.md`.

### …add a setting to the instrument panel

Example: a new whole-number field `max_fret_span`.

1. `src/tabapp/instrument_config.py`: add the field to `InstrumentConfig` with a default;
   give non-int fields a type branch in `from_dict` (the loop over `dataclasses.fields`);
   check its range in `InstrumentConfig.check()` with a sentence for the player in the
   same style as the others, e.g. `_whole_number("Max fret span", self.max_fret_span, 1, 12)`
   gives "Max fret span must be a whole number from 1 to 12." (put the limits in a
   module constant such as `REACH_RANGE`, so the page test can import them); pass it on in
   `build()` in both branches: `dataclasses.replace(PRESETS[...], ...)` for a preset and
   `custom(...)` for a custom tuning (which also sets `written_octave_shift=-1`, the
   guitar-family assumption).
2. If the solver needs it: add it to `Instrument` in `src/tabsolver/instrument.py` (with a
   check in `__post_init__`) and use it where it matters (`shapes.py`, `cost.py`).
3. The view gets it for free (`**self._cfg.to_dict()` in `Session.view`), as do
   `POST /api/instrument` (`_CONFIG_FIELDS` is built from the dataclass), settings and
   project files (old files without the key get the default).
4. `src/tabapp/web/index.html`: add a labelled `<input id="max_fret_span">` inside
   `#instrument-form`.
5. `src/tabapp/web/app.js`: add it to `els`; add it to `TEXT_FIELDS` (text and number
   inputs: commit on change/Enter, Escape undoes) or give it its own `change` listener in
   `wireInstrumentForm` (selects); set it from the view in `renderInstrument`
   (`setField(...)`); add it to `BUSY_FORM_CONTROLS`.
6. Tests: `tests/app/test_instrument_config.py` (validation), `tests/app/test_session.py`
   (`set_instrument` re-solves and saves). The id check in `tests/app/test_web_assets.py`
   runs automatically. Add `instrument.max_fret_span` to the instrument table in
   [API.md](API.md) (`tests/test_docs.py` fails until you do).

### …add a field to the view and show it on the page

1. Score data: add the key in `src/tabapp/viewmodel.py` (`build_score_view`,
   `_moment_view`, `_note_view` or `_flag_view`). Session data: add it in `Session.view()`
   or `_document_view()` in `src/tabapp/session.py`.
2. Compute everything shown in Python (wording, rounding, plurals); JavaScript only places it.
3. Draw it: `src/tabapp/web/app.js` in the matching `render*` function (status bar:
   `renderStatus`; Problems: `renderProblems`; header: `renderHeader`), or in
   `src/tabapp/web/tabview.js` for the tab itself (`notationview.js` for the sheet music). Put text in `textContent`, never HTML.
4. Tests: `tests/app/test_viewmodel.py` (score keys; note `VIEW_KEYS` there) or
   `tests/app/test_session.py` (top-level `VIEW_KEYS`), and the key table in [API.md](API.md).

### …add an API command

1. `src/tabapp/session.py`: add a public method that takes the lock, validates, computes the
   new state completely, swaps it in, logs one info line and `return self.view()`. Refuse
   with `SessionError("<sentence for the player>")`; inside an `except` use
   `raise _wrapped(...) from e` so the traceback is logged.
2. `src/tabapp/server.py`: add `def _cmd_<name>(self) -> dict` to `_Handler` (read input
   with `self._json_fields(...)`, `self._json_body()` or `self._query`) and one entry in
   `ROUTES`, e.g. `("POST", "/api/transpose"): "_cmd_transpose"`. Never accept a file path
   from the request (`test_no_route_handler_takes_a_path_from_the_body` checks).
3. `src/tabapp/web/app.js`: call it as `runCommand(() => post("/api/transpose", {...}))`.
4. Tests: the session method in `tests/app/test_session.py`; the route in
   `tests/app/test_server.py` (and bump `len(ROUTES) == 11` in
   `test_routes_table_points_at_handler_methods`). Document the route in [API.md](API.md)
   (`tests/test_docs.py` checks).

### …add a bridge method (native window only)

Use the bridge only for what needs the desktop: native dialogs, file paths, launching things.

1. `src/tabapp/desktop.py`: add a public method on `Bridge`, decorated with `@_contained`
   (errors become `{"error": ...}`); keep state in `_`-prefixed attributes (pywebview
   exposes every public attribute). Add the name to `_BRIDGE_METHODS` (the window self-test
   compares the list exactly). File dialogs go through `self._dialog("OPEN"|"SAVE", ...)`;
   filters must look like `"Label (*.ext;*.ext)"`.
2. `src/tabapp/web/app.js`: `const api = bridge(); if (api) runCommand(async () =>
   bridgeView(await api.my_method()))`. Provide a browser-mode fallback or hide the control
   when `bridge()` is null (see `fillScannerDialog`).
3. Tests: `tests/app/test_desktop.py` with the fake window there; update
   `test_bridge_exposes_only_its_four_methods`. Add a row to the bridge table in
   [API.md](API.md).

### …add an export format

1. `src/tabapp/session.py`: add the name to `EXPORT_FORMATS` and a branch in `_build_export`
   returning `(suggested file name, bytes)`.
2. `src/tabapp/server.py`: add the suffix's content type to `_EXPORT_TYPES` (otherwise it is
   served as `application/octet-stream`).
3. `src/tabapp/desktop.py`: add the suffix's label to `_SAVE_LABELS` for the Save dialog.
4. `src/tabapp/web/index.html`: add a `role="menuitem"` button with `data-format="<name>"`
   inside `#export-menu`; `app.js` wires every menu item automatically.
5. Tests: `tests/app/test_export.py` (update `test_formats`, which asserts the exact tuple);
   `--selftest` builds every format automatically. Update the table in [API.md](API.md).

### …change how the tab is drawn

- Layout and geometry: `src/tabapp/web/tabview.js`. Constants at the top (`STRING_GAP`,
  `MIN_COLUMN`, `MAX_COLUMN`, ...); column widths in `columnWidth`; line breaking in
  `packSystems`; one line of tab in `drawSystem`; fret numbers in `placedNote`; unplaced
  notes in `unplacedNote`; flag marks in `drawUnplayableMark` and `drawCloseCall`.
- Colours and fonts: `src/tabapp/web/style.css` (tokens on `:root`, redefined for dark mode;
  drawing classes `tab-*`).
- What is drawn (labels, which column is flagged, titles): Python, in
  `src/tabapp/viewmodel.py`.
- The text tab (command line and text export) is `ascii_tab` in `src/tabsolver/render.py`,
  tested in `tests/test_render.py`.
- Check by hand with the checklist below in light and dark mode and at 900 px wide.

### …change how the sheet music is drawn

- What is drawn (staff positions, stems and where they end, flags, dot and tie sides,
  accidentals, rest rows, the clef, its label and small 8, key-signature positions):
  Python, `src/tabapp/notation.py` (`build_notation` and its helpers `_stems`,
  `_accidentals`, `_measure_views`, `clef_view`, `key_positions`), tested in
  `tests/app/test_notation.py`. Where heads, rests and tie continuations land in the
  columns, the extra columns and their order, signatures per column: `notation_layout` and
  `_mark_signatures` in the same file, tested in `tests/app/test_viewmodel.py`. Both run
  once per document and part; the view only joins the result (keep it that way: a test
  bounds the view's cost on a 300-bar piece).
- Pixels: `src/tabapp/web/notationview.js`. Constants at the top (`STEP`,
  `HEAD_RX`, `CLEF_WIDTH`, ...); glyph sizes and offsets in `CLEF_GLYPH`,
  `ACCIDENTAL_GLYPH`, `REST_GLYPH` (tuned on Segoe UI Symbol); one head in `drawHead`;
  rests in `drawRests`; the staff, bar lines and the joining line in `drawStaff`. The room
  the staff needs (column extras, leads, prefix, ink above and below) is measured there too
  and used by `tabview.js` (`measureLayout`, `packSystems`, `staffGeometry`, `drawSystem`).
- Colours: the `nv-*` classes in `src/tabapp/web/style.css`.
- Check by hand with **Show sheet music** on, in light and dark mode, at 1400 and 900 px
  wide (see the checklist below), and with it off: the tab must not change.

### …add a notation feature (e.g. beams)

1. Reading: if it needs something from the file (for beams, `<beam>`), add a field to
   `WrittenNote` (or `WrittenRest`/`WrittenMeasure`) in `src/tabsolver/musicxml.py` and
   fill it in `_notation_of`; test in `tests/test_musicxml_notation.py`.
2. Decision: compute what is drawn in `src/tabapp/notation.py` (for beams: which heads
   form a group and the beam's slope; the stems of a beamed group then end on the beam, so
   `_stems` changes too) and add the key to the head dicts; test in
   `tests/app/test_notation.py`.
3. View: add the key to `NOTE_KEYS`/`TIED_KEYS`/`REST_KEYS` in `src/tabapp/notation.py`
   (or a new column key in `_empty_extras` and `build_score_view`); document it in
   [API.md](API.md) (`tests/test_docs.py` fails until you do).
4. Drawing: `src/tabapp/web/notationview.js` (`drawHead`/`flag` for beams), and extra
   room in `inkExtent` if it reaches further from the staff. Styles in `style.css`.
5. Remove the item from [OPEN-ITEMS.md](OPEN-ITEMS.md) and check by hand.

### …add a new kind of correction

Corrections change written symbols and let the pitches be derived again; keep it that way.

1. File edit: a public function in `src/tabsolver/musicxml_edit.py` with the shape of the
   others (`src, dst, *, part=0, ...) -> EditResult`). Check arguments first (a plain
   `ValueError` sentence, nothing written), make an `_Edit`, change `edit.symbols` (written
   step, octave, printed accidental) and/or the tree, and end with `edit.finish(dst)` (it
   re-derives every alteration, writes the file and builds the id map; pass `created=` for
   a new note). Never change timing. Test in `tests/test_musicxml_edit.py` with `run(..., changed={...})`,
   which checks the id map against `read_score`, that `read_notation` still reads the
   result, and that only the notes in `changed` changed their sounding pitch (`check_pitches`); also check that unrelated elements are untouched (`without_notes`, `xml_of`).
   Shared engraving rules (keys, clefs, accidentals) belong in `src/tabsolver/written.py`.
2. The op: a branch in `parse_correction` (`src/tabapp/corrections.py`) with an exact key
   set, its log text and its `focus_on` (`"same"`, `"new"` or None). `Session.edit` needs
   no change. Test through `Session.edit` in `tests/app/test_session_edit.py`, including
   undo/redo and pins.
3. Page: a control in `index.html` (in `#fix-note` for a note, `#music-panel` for the
   piece) that calls `correctNote({op: ...})` or `correct({op: ...})` in `app.js`; it only
   sends the op. A choice list comes from the view (like `key_choices`, built in
   `src/tabapp/notation.py`). Add the id to `REQUIRED_IDS` in
   `tests/app/test_web_assets.py`.
4. Document the op in [API.md](API.md#post-apiedit) and the control in the README
   ("Fixing scanner mistakes"); check by hand with and without **Show sheet music**.

### …support another scan engine

An engine is a command line that turns a page into MusicXML files in a folder. There are two
today (homr and Audiveris); homr, the second one added, is the model for a third.

1. `src/tabapp/scan.py`: add the id and name to `ENGINE_NAMES` and the id to
   `ENGINE_CHOICES`; write `<engine>_command(exe, src) -> list[str]`, a finder like
   `find_homr`, and `transcribe_<engine>` returning a `ScanResult`. `run_scan` already runs
   any command, collects `*.mxl/*.musicxml/*.xml` below a folder, applies the time limit
   and kills the process tree. Teach `progress_message` the program's log lines (or return
   `None` to keep the text). Put the program into `_AUTO_ORDER` where it belongs: the order
   is the order of trust for that kind of file, and each later program is a fallback.
   The second reading and the salvage run in `transcribe` are Audiveris-specific (they read
   Audiveris' log, its `.omr` book and use its `-constant` options).
2. `src/tabapp/settings.py`: a `<engine>_path` field (`Session.set_scanner_path` stores a
   location under that name).
3. `src/tabapp/session.py`: a command-builder argument for `Session` (tests pass a fake),
   an entry in `_scanner_programs`, an `_<engine>_attempt` used by `_start_scan`, and the
   texts in `_SCANNER_ABOUT`, `_SCANNER_LINKS` and `_ENGINE_LABELS`. A program that writes
   next to its input needs its own copy of the page in its own folder, as homr has.
4. `src/tabapp/desktop.py`: add the program's web page to `_EXTERNAL_URLS`. The page itself
   needs no change: the Scanner dialog is built from `scanner.programs` and
   `scanner.choices`.
5. Tests: `tests/app/test_scan.py`, `tests/app/test_session_scan.py` (stand-ins
   `tests/app/fake_audiveris.py`, `tests/app/fake_homr.py`), a safety net like
   `_no_real_homr` in `tests/app/conftest.py`, plus an opt-in test like
   `tests/app/test_homr_real.py` with its marker in `pyproject.toml`.
6. Docs: the view keys in [API.md](API.md) (checked by `tests/test_docs.py`), the README's
   Scanning section, [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

### …change which bars are marked as not adding up

`uneven_bars` in `src/tabapp/barcheck.py` decides (per voice: notes, chords once, printed
rests, against the time signature in force), `_rest_only` decides which of those bars are
only named and not marked, and `bar_hints` writes the Problems-panel sentences. The session
shows the result for scans only (`_score_view`). Tests: `tests/app/test_barcheck.py`. The
mark itself is drawn by `drawMeasureNumber` in `src/tabapp/web/tabview.js` (class
`tab-measure is-uneven` in `style.css`).

### …support another external editor

The hand-off needs a program that converts MusicXML to a file it edits natively and back
from the command line, and opens its window on a file.

1. A module like `src/tabapp/musescore.py`: a finder, `convert_command(exe, src, dst)`,
   `open_command(exe, file)` and its download URL. `musescore.convert` and `launch` work for
   any program that writes `dst` and exits 0.
2. `src/tabapp/session.py`: the commands come from `Session(musescore_convert_command=...,
   musescore_open_command=...)`; the finder, `_EDIT_FILE` (its suffix decides the native
   format), `_NO_MUSESCORE` and the `external` part of `view()` (`program`,
   `download_url`) name MuseScore. A second editor at the same time would need a choice in
   `Settings` and in the view.
3. Page: the MuseScore dialog in `index.html` and `fillMuseScoreDialog` in `app.js`;
   `Bridge.open_external` allows only the URLs in `_EXTERNAL_URLS` (`desktop.py`).
4. Tests: `tests/app/test_musescore.py`, `tests/app/test_session_external.py` with a fake
   like `tests/app/fake_musescore.py`, and a marked opt-in test like
   `tests/app/test_musescore_real.py`.

### …change a solver weight or rule

- Weights: defaults in `Weights` in `src/tabsolver/cost.py`; formulas in `shape_cost`,
  `move_cost`, `shift_cost`. Nothing passes other weights in, so the defaults are what the
  app and command line use.
- Validity rules: `src/tabsolver/shapes.py` (`_candidates` rule 1, `_string_assignments`
  rule 2, `_fingerings` rules 3–6, `_barre_is_clear` rule 7, `_in_reach` rule 8). Keep
  `why_unplayable` in step.
- Search: `src/tabsolver/solver.py`. If `move_cost` stops being "infinite or a function of
  the two positions", the grouping in `_step`/`_backward` is no longer exact; update it and
  the reasoning in its docstring, and keep `tests/test_solver_oracle.py` passing.
- Tests: `tests/test_shapes.py`, `tests/test_cost.py`, `tests/test_solver.py`,
  `tests/test_alternatives.py`, `tests/test_solver_oracle.py`. Explain in
  [SOLVER.md](SOLVER.md).

### …make the solver prefer or avoid something and see the effect

1. Pick the weight ([SOLVER.md](SOLVER.md#8-tuning-weights) lists what each does).
2. Compare old and new on real pieces before changing the default: run the comparison
   script in [SOLVER.md](SOLVER.md#8-tuning-weights) with `Weights(<name>=<value>)`. It
   prints every note whose string/fret changed and both total costs. On the sample with
   `Weights(shift_count=1.5)` it prints no changed notes at all, only the two (equal) total
   costs, so try a longer piece to see an effect.
3. Try at least the sample, a chordal piece and a fast single-line piece. When happy,
   change the default in `Weights`, run `python -m pytest`, fix the expectations that moved
   on purpose, and record the change in [DECISIONS.md](DECISIONS.md).

### …check tab quality

The pieces in `tests/reference` come with a tab known to be good. See how many notes the
solver puts on the same string and fret, and then try another weight:

```
python -m tabsolver.compare tests/reference/guitar
python -m tabsolver.compare tests/reference/guitar --weight shift_count=1.5
```

Each line is one piece; the notes that differ are listed under it. `tests/test_reference_tabs.py`
pins the numbers, so change `EXPECTED` there when a change makes them better, and say why in
the commit.

To add a piece, follow `tests/reference/README.md`.

### …change the wording of a message the player sees

| Message | Where |
| --- | --- |
| Opening, pins, exports, scans ("Cannot open …", "Open a piece first.") | `SessionError(...)` / `_wrapped(...)` in `src/tabapp/session.py`; `_reason` for file errors; `_NO_SCANNER` |
| Why a file is unreadable ("not valid XML", …) | `ValueError` texts in `src/tabsolver/musicxml.py` and `src/tabapp/project.py` |
| Invalid instrument settings ("Capo must be a whole number from 0 to 18.", `"H4" is not a note name. …`) | `InstrumentConfig.check` in `src/tabapp/instrument_config.py`. The solver's own terse texts (`Instrument.__post_init__`, `parse_pitch`) are only seen on the command line |
| Flag sentences ("F would have to be let go to play B") | `_MESSAGES`, `_flag` calls and `_close_call` in `src/tabsolver/solver.py` (shared with the command line) |
| Flag titles, range hint | `FLAG_TITLES`, `RANGE_HINT` in `src/tabapp/viewmodel.py` |
| Scan progress and failures | `_STEP_TEXT`, `ScanError` texts in `src/tabapp/scan.py` |
| Generic errors | `GENERIC_ERROR` in `src/tabapp/desktop.py`; 500 text in `src/tabapp/server.py`; `NOT_ANSWERING` in `src/tabapp/web/api.js` |
| Notices ("Removed 1 pin that no longer fits.") | `_note_dropped_pins`, `_scan_worker` in `src/tabapp/session.py` |
| Fixed page text, summaries ("1 note cannot be placed") | `src/tabapp/web/index.html`; `problemSummary`, `renderStatus` in `src/tabapp/web/app.js` |
| Command-line flag kind ("cannot be played") | `_KIND_TEXT` in `src/tabsolver/render.py` |

Then search the tests for the old text (many assert exact messages) and update them:
`git grep -n "old text" tests`. Player messages: plain words, no class names or tracebacks,
end with a full stop.

### …debug a wrong tab for one bar

1. Reproduce outside the app with the same instrument:

   ```
   python -m tabsolver.cli piece.musicxml -o out.musicxml --instrument guitar --capo 2
   ```

   For a `.tabproj`, export MusicXML from the app first, or read the project's `musicxml`
   text into a file. The note ids the app uses are the same as `--pin ID:STRING:FRET` ids.
2. Print placements, alternatives and costs for the bar (change the path and bar number):

   ```python
   from pathlib import Path
   from tabsolver.cost import Weights, shape_cost
   from tabsolver.instrument import PRESETS
   from tabsolver.musicxml import read_score
   from tabsolver.pitch import pitch_name
   from tabsolver.score import moments
   from tabsolver.shapes import shapes_for
   from tabsolver.solver import solve

   inst = PRESETS["guitar"]
   score = read_score(Path("piece.musicxml"), default_octave_shift=inst.written_octave_shift)
   sol = solve(score, inst)
   for n in score.notes:
       if n.measure == "4":
           print(n.id, pitch_name(n.pitch), "beat", n.beat, "->", sol.placements.get(n.id))
           for a in sol.alternatives.get(n.id, []):
               print("    string", a.string, "fret", a.fret, "+%.2f" % a.extra_cost)
   for f in sol.flags:
       print(f)
   # Every shape of one moment with its own cost (here bar 4, beat 3, the flagged one):
   m = next(m for m in moments(score)
            if score.by_id(m.starting[0]).measure == "4" and score.by_id(m.starting[0]).beat == 3)
   print("with the held notes:", shapes_for([score.by_id(i) for i in m.sounding], inst))
   for s in shapes_for([score.by_id(i) for i in m.starting], inst):
       print(round(shape_cost(s, inst, Weights()), 2), s)
   ```

   On the sample this prints, for bar 4:

   ```
   15 F2 beat 1 -> Placement(note_id=15, string=6, fret=1, finger=1)
       string 6 fret 1 +0.00
   14 B4 beat 3 -> Placement(note_id=14, string=1, fret=7, finger=4)
       string 1 fret 7 +0.00
       string 2 fret 12 +0.50
       string 3 fret 16 +0.90
   ```

   and for bar 4, beat 3, `with the held notes: []` (the low F still ringing and the B
   cannot be held together, hence the "F would have to be let go to play B" flag),
   followed by the B's own shapes, in `shapes_for` order (not sorted by cost):
   `0.4 Shape(placements=(Placement(note_id=14, string=1, fret=7, finger=4),), position=4, barre=False)`.

3. Wrong octave (everything high or flagged out of range)? Compare with `--octave-shift`;
   the reader's rule is in `_shift` in `src/tabsolver/musicxml.py`.
4. Turn the case into a test: build the notes with `note(...)`/`seq(...)` from
   `tests/helpers.py` (or a tiny file with `xml_score`) in `tests/test_solver.py`, assert the
   placement you expect, watch it fail, then fix the rule or weight.
5. In the running app, `--debug` logs each request; every opened file logs
   `opened <name>: N notes, F flags, solved in T ms`.

## Manual UI checklist

Run after changing anything under `src/tabapp/web/` (browser mode is fine:
`python -m tabapp --browser`):

- [ ] Empty state shows; "Try the sample piece" opens it.
- [ ] The tab draws with 6 lines and 4 bars; bar 1 is 0-3-5-3 over a low F at fret 1, bar 2
      an open C chord (x32010), the grace note is small.
- [ ] The flagged column in bar 4 is tinted and has a mark; the Problems panel lists one
      flag, "Held note released"; clicking it scrolls to and flashes the column. (The sample
      has no close call; `tests/reference/guitar/scale_c_major.musicxml` shows one.)
- [ ] Click the first note: the popover lists 2 or more alternatives with costs.
- [ ] Pick string 2 fret 5: the note redraws as pinned and "Clear all pins (1)" appears.
- [ ] Unpin from the popover; the pin disappears.
- [ ] Set capo to 2: the string labels change (F# C# A E B F#).
- [ ] Choose "Bass, 4 strings": 4 lines, the range hint, struck-through unplaced notes.
      With a pin set first, the "Removed 1 pin" toast appears.
- [ ] Switch back to Guitar.
- [ ] Export → Text downloads (browser) or opens a Save dialog (window).
- [ ] Resize to 900 px wide: panels become drawers, no horizontal page scrollbar.
- [ ] Dark theme renders legibly.
- [ ] Keyboard: Tab reaches a fret number, Enter opens the popover, Escape closes it.
- [ ] Switch **Show sheet music** on: a treble staff above each line of tab; bar 1 is E5 G5
      A5 G5 (stems up) over a whole-note F3 with three ledger lines, bar 2 a C4–E5 chord on
      one stem and a C5 tied into bar 3, bar 3 a small grace D5 and a half rest, bar 4 a
      half rest and B5 over the F3. Every head is exactly above its fret number.
- [ ] Click a notehead: the same popover opens and both the head and the fret number are
      outlined. The head is not a second Tab stop.
- [ ] Reload: the switch is remembered. Switch it off: the tab looks exactly as before.
- [ ] Space on the focused switch toggles it.
- [ ] Corrections (sheet music on): Key signature "3 sharps" draws three sharps and changes
      the frets of the Cs and Gs ("1 correction"); Ctrl+Z restores it. Click the second
      notehead, press ArrowUp twice: head and fret number move (G to B, fret 3 to 7) and the
      popover stays on the note. ♯, ♮, None each redraw and show as pressed. "Add note
      above" selects the new note; "Delete note" removes it and closes the popover. Ctrl+Z
      back to the start. With the sheet music off, the first correction shows the hint toast.
- [ ] Edit in MuseScore (MuseScore installed): open the sample, click **Edit in MuseScore…**:
      the banner says `Opening the piece in MuseScore…`, then MuseScore's window opens on
      "Tab Solver edit" and the banner offers **Load changes** and **Done**. Change a note
      in MuseScore and press Ctrl+S: within 2 s `Saved changes are waiting.` appears. **Load
      changes** redraws the tab ("1 correction"); Ctrl+Z brings the old music back; **Done**
      hides the banner. Close MuseScore yourself.
- [ ] Without MuseScore (e.g. `MUSESCORE_EXE` unset and MuseScore not installed), **Edit in
      MuseScore…** opens the MuseScore dialog with "MuseScore not found" and **Get MuseScore**.
- [ ] Browser console shows no errors.
