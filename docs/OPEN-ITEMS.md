# Open items

The maintainer's to-do list: known issues, small defects and missing tests, each checked
against the code on 2026-11-25. Most useful first within each area. Format: **what** — where —
why it matters. Remove a line when it is done.

## Top of the list

1. **Custom tuning reads guitar music an octave high** — `InstrumentConfig.build` (`src/tabapp/instrument_config.py`) calls `custom()`, whose `written_octave_shift` is 0 — choosing "Custom tuning" (even with the standard tuning) and Octave "Auto" moves a plain guitar file up an octave (the sample's first note goes from E4 at fret 0 to E5 at fret 12). Give custom instruments the guitar/bass default (-1), or a setting for it.
2. **Browser fallback of the exe never ends** — `main()` in `src/tabapp/__main__.py` — when the window cannot open, the windowed exe opens the browser and then waits for Ctrl+C, which it can never receive; it keeps running until killed in Task Manager. Show a message and exit when the browser tab goes away, or add a "Quit" route/button.
3. **Real native dialogs and real scans untested by hand** — `Bridge.open_dialog`, `save_dialog`, `choose_scanner` (`src/tabapp/desktop.py`); scanning real printed pages — only fake windows and one synthetic page were tested. Click through all three dialogs in the built exe and scan a few real PDFs.
4. **Scan robustness (wanted)** — `src/tabapp/session.py`, `src/tabapp/scan.py`:
   - `_start_scan` has no `_closed` check: a scan started after `close()` recreates the work folder and stays "running".
   - `run_scan` kills the scanner only on timeout; add `except BaseException: kill_tree(proc); raise` so an interrupted wait never leaves Audiveris running.
   - If `Thread.start()` fails in `_start_scan`, the state is already "running" and stays so; set the state after a successful start, or restore it and remove the `scan-N` folder.
   - A late output line from a previous scan's reader thread (alive past the 5 s join) can overwrite the next scan's progress text; tag output with the scan number in `_scan_output`.
5. **Weights are untuned first guesses** — `Weights` in `src/tabsolver/cost.py` — tab quality on real pieces depends on them; tune on a set of real pieces (see [SOLVER.md](SOLVER.md#8-tuning-weights)) and keep that set as regression tests.

## Solver (`src/tabsolver/`)

- **One bad note unplaces its whole moment** — `_solve_segments` in `solver.py` — in a chord with one out-of-range note, the in-range notes get no tab either; place the notes that fit and flag only the rest.
- **`shapes_for` is ~60 % of solve time** — `shapes.py` — cache the pitch-level enumeration (assignments and fingerings depend on pitches and pins, not note ids).
- **`Score.by_id` is a linear scan** — `score.py` — called per note by `viewmodel._moment_view` and `render.ascii_tab`, so building the view is quadratic in the number of notes; keep a dict.
- **Misleading reason with extreme weights** — `solver.py` — `Weights(shift_count=inf)` with no shift-free path flags `too_wide`; `barre=inf` makes `total_cost` NaN. Old behaviour, kept on purpose.
- **Close-call text shows "+0.0"** — `_close_call` in `solver.py` — extras below 0.05 print as "+0.0" (the page says "same" instead).
- **Illegal pin reported as `same_string`** — `why_unplayable` in `shapes.py` — only reachable for unison notes pinned to different spots; a dedicated reason would be clearer.
- **Non-ASCII digits accepted in pitch names** — `_PITCH_RE` in `pitch.py` uses `\d` ("C٣" parses); use `[0-9]`.
- **Duplicated code** — the tuning-parse line in `_preset` and `custom` (`instrument.py`); the absolute fret computed twice in `shape_cost` (`cost.py`).

## MusicXML (`src/tabsolver/musicxml.py`)

- **Cue notes are read as ordinary notes** — `_walk` ignores `<cue/>` — they get tab and count as notes. Decide whether to skip them.
- **Comments, DOCTYPE and processing instructions are dropped on write** — `write_tab`, `to_plain_xml` — ElementTree loses them; notation programs do not need them, but the output is not a byte-for-byte copy plus tab.

## Session and settings (`src/tabapp/`)

- **Instrument errors are programmer-worded** — `Instrument.__post_init__` messages pass through `Session.set_instrument` unchanged ("capo must be between 0 and frets - 1", "reach values must be at least 2"); rewrite them for the player in `session.py` or `instrument_config.py`.
- **Text export says "cannot be played" for released held notes** — `_text_export` uses `format_flags` (`src/tabsolver/render.py`), while the page says "Held note released" (`FLAG_TITLES`).
- **`view()` checks the disk on every call** — `find_audiveris` in `Session.view` — cheap today, but every command that returns the view pays for it; cache with a short lifetime.
- **Unknown `set_instrument` keys are silently ignored** — `_merged_config` — log them at DEBUG to catch page/server mismatches.
- **The defensive catch-all in `_load_music` would re-wrap a `SessionError`** raised inside its `try` (none is today).
- **`Settings.save` leaves `settings.json.tmp` on failure** — `settings.py`.
- **"Unknown instrument" check is written three times** — `instrument_config.py` (`from_preset`, `build`, `tuning_text`).

## Server (`src/tabapp/server.py`)

- **HTML Host check runs on the raw path** — `_dispatch` checks `path.lower().endswith(".html")` before decoding, so `/index%2Ehtml` serves the page (with the token) without the Host check; check the decoded name from `_static_name` (wanted).
- **A body-read timeout is reported as a logged 500** — a client that stalls mid-body hits the 15 s timeout inside `_read_body`; reply 408/400 without an error log.
- **`http.server`'s own error replies lack the common headers** — malformed request lines are answered by `BaseHTTPRequestHandler.send_error` without `Cache-Control`/`nosniff`.
- **A 413 with a large body in flight may reset the connection on Windows** before the client reads the reply.

## Page (`src/tabapp/web/`)

- **Some formatting is done in JavaScript** — `app.js`: plurals in `problemSummary`, one-decimal costs in `formatExtra` and `renderStatus` — against the "Python decides what is shown" rule; move the strings into the view.
- **Input limits are hard-coded and partly wrong** — `index.html`: reach inputs allow 1 though the solver needs at least 2; capo max 24 and frets max 36 regardless of the instrument; the Octave select offers +1 to -2 while the model accepts -3 to 3 (a saved -3 shows a blank select). Take limits from the view.
- **`app.js` is over 1000 lines** — split the scanner dialog, export menu and popover into modules.
- **A background refresh can drop text being typed** — the full re-render after a scan or the first load disables form fields for a moment.
- **Focus is lost when the focused pin row is rebuilt**; controls look disabled only after 150 ms (clicks meanwhile are ignored by design).
- **Original-page cache key** — `renderOriginal` keys the shown scan on kind, name and parts; two scans of different files with the same name and parts show the old image.
- **Accessibility**: no roving tabindex for notes (every note is a Tab stop); resize re-wrap uses rAF rather than a trailing debounce.

## Window (`src/tabapp/desktop.py`)

- **`save_dialog` builds the export twice** (once for the name, once to write); add a name-only helper in `Session`.

## Build (`packaging/`)

- **Not code-signed** — SmartScreen warns on first run; sign `TabSolver.exe`.
- **Not verified by hand**: double-clicking the exe shows no console; the icon at 16 px (draws 3–4 staff lines at small sizes, by design); the timeout/`taskkill` branch of `build.ps1`.

## Tests (`tests/`)

- **Suite time grew from ~20 s to ~80 s** — profile with `python -m pytest --durations=15` (server and scan tests are the suspects).
- **Possible flake**: `test_stalled_client_times_out_and_does_not_block_others` (`tests/app/test_server.py`) relies on `threading.active_count`; the close-versus-start scan race tests are not deterministic; two parallel scan requests are untested.
- **Skipped on Windows**: the symlink case of `test_static_file_must_resolve_inside_web_dir`.
- **Missing tests**: preset reach values and the top-fret boundary of `positions`; `Score.of`/`by_id` and two grace notes at one onset; capo in `shape_cost`, unison de-duplication, `move_cost` partial overlap; `ascii_tab` with a unison, an over-long measure, a `!` line per block; `tab-solver` `--frets`/`--capo` overrides, unknown `--instrument`, malformed `--pin`; `setup_logging(debug=True)` and handler swap; `data_dir` `APPDATA`/home fallbacks; `octave_shift` boundaries, unnormalised custom tuning text, `build()` with an unknown preset; projects with an empty name or extreme pin values.
- **Tidiness**: imports in the middle of `tests/test_shapes.py`; a comment between a decorator and its function in `tests/app/test_export.py`; the file-filter test hard-codes its count and a helper is defined after use in `tests/app/test_desktop.py`; `test_selftest_accepts_a_file_argument` (`tests/app/test_selftest.py`) passes a missing file, so it proves parsing but not opening.
