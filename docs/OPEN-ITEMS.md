# Open items

The maintainer's to-do list: known issues, small defects and missing tests, each checked
against the code on 2026-11-25. Most useful first within each area. Format: **what** — where —
why it matters. Remove a line when it is done.

## Top of the list

1. **Native Open/Save/Choose dialogs not yet clicked by a person** — `Bridge.open_dialog`, `save_dialog`, `choose_scanner` (`src/tabapp/desktop.py`) — only fake windows were tested. Click through all three in the built exe.
2. **Few real printed pages tried** — besides the synthetic page (`tests/fixtures/scan_page.png`), one phone photo was scanned on 2026-11-25: it opens (after the salvage and no-movement fixes). Since the curved-page second reading (2026-11-26) all 16 of its bars and its clef are read (102 notes, about 60 s); its key signature is still read as 1 sharp instead of 3 and a few rhythms are wrong, because the photo is small (staff lines 11 pixels apart). With homr (2026-11-27) the same photo gives 109 of its 110 notes in the right place and the right key in 37 s. That is the only real page homr was tried on: scan a few real PDFs, flatbed scans and photos with both programs; time a full page.
3. **"Edit in MuseScore" not clicked through by a person** — `Session.start_external_edit` / `load_external_edit` — on 2026-11-26 the real MuseScore window was opened from the page and a save was simulated by converting over the hand-off file from a terminal; nobody has yet edited in MuseScore's window and pressed Ctrl+S there. Do that once (also with a first-run MuseScore showing its welcome dialogs).
4. **Weights are tuned on a small reference set** — `Weights` in `src/tabsolver/cost.py` — tab quality on real pieces depends on them; they are tuned on `tests/reference` (8 pieces, 187 notes), not on many players: add pieces you know (see [SOLVER.md](SOLVER.md#8-tuning-weights)).
5. **The exported tab staff has never been opened in the real MuseScore** — `test_real_musescore_keeps_the_tab_staff` in `tests/app/test_musescore_real.py` is written and skips where MuseScore is missing (it was missing on the computer it was written on). Install MuseScore Studio 4, run `python -m pytest -m realmusescore -v`, then open an exported `.tab.musicxml` once and look for a tab staff under the notes with the fret numbers Tab Solver shows; play it too and listen whether MuseScore plays every note twice (the two staves are not linked in the file). Also open one guitar-plus-tab file written by MuseScore itself in Tab Solver, to check the fold on real output (each note once, its tab on it). If the test fails, report MuseScore's output for the first differing note; do not loosen the test.

## Public repository

- **No download for people who do not build** — there is no GitHub Release; the README tells readers to build `dist\TabSolver` themselves. A release needs the zip of that folder (licence files are already in it) and a note about the unsigned `.exe`.
- **No contribution notes** — `CONTRIBUTING` and issue templates are not written.
- **The screenshot is made by hand** — `docs/screenshot.png` (the sample piece, sheet music on, 1280 × 860, dark) was taken on 2026-11-28 with headless Edge from the app in browser mode; retake it when the page changes visibly. It is out of date now: it still shows a close call that the sample no longer has (since the margin went to 0.15).

## Solver (`src/tabsolver/`)

- **`shapes_for` is ~60 % of solve time** — `shapes.py` — cache the pitch-level enumeration (assignments and fingerings depend on pitches and pins, not note ids).
- **Misleading reason with extreme weights** — `solver.py` — `Weights(shift_count=inf)` with no shift-free path flags `too_wide`; `barre=inf` makes `total_cost` NaN. Old behaviour, kept on purpose.
- **Close-call text shows "+0.0"** — `_close_call` in `solver.py` — extras below 0.05 print as "+0.0" (the page says "same" instead).
- **Illegal pin reported as `same_string`** — `why_unplayable` in `shapes.py` — only reachable for unison notes pinned to different spots; a dedicated reason would be clearer.
- **Non-ASCII digits accepted in pitch names** — `_PITCH_RE` in `pitch.py` uses `\d` ("C٣" parses); use `[0-9]`.
- **Duplicated code** — the tuning-parse line in `_preset` and `custom` (`instrument.py`); the absolute fret computed twice in `shape_cost` (`cost.py`); `Pins` is defined twice (`shapes.py` and `src/tabapp/session.py`); the tuning text is joined from `open_strings` in both `instrument_config._tuning_of` and `cli._run`.
- **Three spellings of "a real int"** — `_is_int` in `src/tabapp/instrument_config.py` and again in `src/tabapp/project.py`; `type(v) is int` in `session.py` (`_check_pin_input`, `_requested_part`). One helper would do.

## MusicXML (`src/tabsolver/musicxml.py`)

- **Cue notes are read as ordinary notes** — `_walk` ignores `<cue/>` — they get tab and count as notes. Decide whether to skip them.
- **Guitar Pro's and TuxGuitar's reading of the export is not checked** — `write_tab` — the shape was chosen from what MuseScore writes and reads, not from trying these programs.
- **A tab staff above the notation, or one that is not a plain copy, is not folded** — `_fold_tab_staves` leaves such a part as it was, so its notes show twice (decision T1).
- **A file's own tab is read but not offered as pins** — `read_tab` returns the strings and frets of a file, but nothing turns them into pins for the player.
- **A part with more than four voices gets more than four voices on its tab staff** — `write_tab` — MuseScore may not accept that many on one staff. Tab-staff voices are numbered from 5 for staff 2 (`_tab_voices`), so a one-staff piece that already uses voice 5 shares it with the tab staff.
- **A bar whose time unit changes in the middle cannot be exported as MusicXML** — `_measure_on_tab` in `write_tab` — the export is refused with "Could not export …: the time unit changes inside bar N; a tab staff cannot be added." Before the tab staff such a piece exported. No fallback yet (the text and project exports still work).
- **A `<direction>` between an unplaced chord note and the next chord note leaves that copy's `<chord/>` on a rest** — `_measure_on_tab` — on the tab staff the copy then follows a rest; Tab Solver reads it back correctly, other programs may not.
- **A number written with other digits than 0–9 (such as "²") still raises in six places** — `isdigit()` followed by `int()` at the time signature and the clef line in `musicxml.py`, three places in `musicxml_edit.py` and the voice in `notation.py`. The tab is still read; the sheet music is not shown for such a file ("invalid literal for int()" in the log). `_plain_int` in `musicxml.py` already does it right for staff, string and fret numbers and could serve these too.
- **A part with no pitched notes exports with a rest-only tab staff** — `write_tab` — the fold does not take it back in when the file is read again.
- **`musicxml.py` has two jobs and about 1,140 lines** — reading and folding, and writing the tab staff. A split into a third XML module needs the rule "only `musicxml.py` and `musicxml_edit.py` touch XML" in `CLAUDE.md` changed first.
- **Comments, DOCTYPE and processing instructions are dropped on write** — `write_tab`, `to_plain_xml` — ElementTree loses them; notation programs do not need them, but the output is not a byte-for-byte copy plus tab.

## Session and settings (`src/tabapp/`)

- **A project or saved setting with out-of-limit values is refused with a misleading message** — `InstrumentConfig.check` (`src/tabapp/instrument_config.py`) via `load_project` (`src/tabapp/project.py`) — a `.tabproj` with more than 36 frets, a reach above 12 or more than 12 strings now fails as "not a Tab Solver project file."; such a `settings.json` silently falls back to the default guitar. No released version wrote such files, but the message should name the real limit.
- **Scanner output takes the session lock for every line** — the `on_output` closure in `Session._start_scan` — during a long command the reader thread waits, and Audiveris can stall on a full pipe until the command ends (no deadlock). Take the lock only for lines that change the progress text.
- **Small pictures are scanned as they are** — `src/tabapp/scan.py` — upscaling a small photo 2× before scanning was tried by hand: clef, key and time were then recognised on most staves, but pitches were still unreliable. Doing it in the app would need an image library.
- **No button to return to automatic scanner detection** — once a location is chosen in **Scanner…**, `Session.set_scanner_path(engine, "")` exists but nothing on the page calls it; the player must delete `settings.json` or choose the right file.
- **homr was measured on one photo** — `_AUTO_ORDER` in `src/tabapp/scan.py` (homr first for pictures, Audiveris first for PDFs) rests on the owner's phone photo and the synthetic test page. homr on a PDF was tried only with a one-page PDF of that test page; a PDF of several pages, a page with several staves per row and a clean flatbed scan of real music were never compared. Measure a handful and revisit the order.
- **homr is installed by hand** — three commands in the README (a Python environment in `%LOCALAPPDATA%\Programs\homr`). The owner chose this over an install button in the app on 2026-11-27 (decision H2). If its model files are missing, a scan makes homr download about 150 MB with no word from Tab Solver but "Reading the page…"; `homr --init` fetches them beforehand.
- **The two programs' readings are never compared** — a fallback happens only when the first program fails outright. Reading a page with both and keeping, bar by bar, the reading that adds up was the idea behind trying homr; with homr this good on photos it was not built.
- **The bar check is shown for scans only, and is lost with the document kind** — `Session._score_view` shows `uneven_bars` when `document.kind == "scan"`; a scan saved as a project and opened again is a `"project"` and is no longer checked, and a MusicXML file made by another scanning program is never checked.
- **A bar with only rests cannot be marked without the sheet music** — `uneven_bars` lists it and the hint names it, but the tab draws no column for a bar without notes, so its "≠" shows only with **Show sheet music** on (`renderTab` in `src/tabapp/web/tabview.js` drops the extra columns).
- **An unreadable time signature leaves the old one in force** — `uneven_bars` takes the time from `WrittenMeasure.time`, which is `None` both for "no change here" and for a signature the reader could not parse (`3+2/8`); every bar after such a change is then counted against the old one and may be marked.
- **The bar check knows bars by their number** — `moments[].measure` is the printed number, so bars that share a number are never marked (decision H16). Carrying the bar's position to the view would lift that.
- **"Probably only a rest was not read" is a guess** — `_rest_only` in `src/tabapp/barcheck.py` does not mark a bar where a voice stops early while every complete voice rests; a note missed at the end of such a voice would go unmarked (it is still named in the second hint). Tuned on the owner's one photo (bars 8 and 16).
- **homr's version is not checked** — the app runs whatever `homr.exe` it finds; 0.7.1 was tested. `progress_message` matches three of its log lines ("Starting Inference", "Running TrOmr inference on staff image N", "Result was written to"); a version that words them differently only loses the progress text.
- **Stale `%TEMP%\tabsolver-*` folders after a crash** — `Session.close()` removes the work folder, but a killed process leaves it; sweep old ones at start-up.
- **`project.save_project` is used only by tests** — `src/tabapp/project.py`; the app writes projects through `project_bytes`. Remove it or use it.
- **Text export says "cannot be played" for released held notes** — `_text_export` uses `format_flags` (`src/tabsolver/render.py`), while the page says "Held note released" (`FLAG_TITLES`).
- **`view()` checks the disk on every call** — `find_audiveris` in `Session.view` — cheap today, but every command that returns the view pays for it; cache with a short lifetime.
- **Unknown `set_instrument` keys are silently ignored** — `_merged_config` — log them at DEBUG to catch page/server mismatches.
- **The defensive catch-all in `_load_music` would re-wrap a `SessionError`** raised inside its `try` (none is today).
- **`Settings.save` leaves `settings.json.tmp` on failure** — `settings.py`.
- **"Unknown instrument" check is written three times** — `instrument_config.py` (`from_preset`, `build`, `tuning_text`).

## MuseScore hand-off (`src/tabapp/musescore.py`, "Editing in MuseScore" in `session.py`)

- **An unexpected error while loading changes reaches the caller raw** — `Session.load_external_edit` catches only `MuseScoreError` around the conversion; any other exception leaves the hand-off open (nothing sticks) but is not turned into a plain `SessionError`. Wrap it as `start_external_edit` does.
- **MuseScore may re-notate rhythms and voices** — a round trip of the study keeps every pitch, but MuseScore can rewrite voices, rests or tied notes, so note ids (and the page's selection) may shift even where the player changed nothing. Pins are cleared anyway (M3); its layout changes are irrelevant (the app ignores layout).
- **Pins are allowed while MuseScore has the piece, and are cleared by the next load** — M10 keeps pins usable during a hand-off; a load clears them (M3) with a notice. Carrying pins across a load needs note matching.
- **A forced kill of Tab Solver can take MuseScore with it** — `launch` starts it detached, but it is still a child in Windows' process tree, so `taskkill /T` on Tab Solver (as in the self-test scripts) ends it too. A normal close never does (M4).
- **No way back to automatic MuseScore detection from the page** — like the scanner: `Session.set_musescore_path("")` exists, nothing calls it.
- **`view()` checks the disk for MuseScore on every call** — `find_musescore` — as for Audiveris above.

## Server (`src/tabapp/server.py`)

- **A body-read timeout is reported as a logged 500** — a client that stalls mid-body hits the 15 s timeout inside `_read_body`; reply 408/400 without an error log.
- **`http.server`'s own error replies lack the common headers** — malformed request lines are answered by `BaseHTTPRequestHandler.send_error` without `Cache-Control`/`nosniff`.
- **A 413 with a large body in flight may reset the connection on Windows** before the client reads the reply.

## Page (`src/tabapp/web/`)

- **Some formatting is done in JavaScript** — `app.js`: plurals in `problemSummary`, one-decimal costs in `formatExtra` and `renderStatus` — against the "Python decides what is shown" rule; move the strings into the view.
- **Input limits are written into `index.html`** — they match `InstrumentConfig` (a test compares them), but the capo's max is a fixed 35 rather than the current `frets − 1`; the server's message covers the rest. Taking limits from the view would remove the duplication.
- **A failed export in browser mode downloads an error file** — the export menu follows a link to `GET /api/export`; a 400 reply (e.g. a file that can no longer be read) is saved as a small JSON file instead of a toast.
- **`app.js` is over 1000 lines** — split the scanner dialog, export menu and popover into modules.
- **A background refresh can drop text being typed** — the full re-render after a scan or the first load disables form fields for a moment.
- **Focus is lost when the focused pin row is rebuilt**; controls look disabled only after 150 ms (clicks meanwhile are ignored by design).
- **Accessibility**: no roving tabindex for notes (every note is a Tab stop); resize re-wrap uses rAF rather than a trailing debounce.

## Sheet music (`src/tabapp/notation.py`, `src/tabapp/web/notationview.js`)

- **Not drawn yet: beams, slurs, articulations, dynamics, lyrics** — every eighth note gets its own flag; slurs, staccato dots, accents, dynamics and lyrics in the file are ignored. See "add a notation feature" in [DEVELOPMENT.md](DEVELOPMENT.md).
- **Multi-staff parts are drawn on one staff** — `build_notation` places every note of a piano-style part on the staff-1 clef by its written pitch; a bass-clef second staff becomes a pile of ledger lines.
- **Clef changes are not drawn** — the first staff-1 clef is used for the whole piece (`_first_clef`); notes after a clef change are placed for the first clef.
- **No notehead displacement for seconds** — two chord notes a step apart overlap on one side of the stem; accidentals of one chord can collide too (they are not stacked).
- **Rests of several voices may collide** — `upper`/`lower` rows separate two voices, but a rest is not moved away from the other voice's notes.
- **Key changes do not cancel the old key** — a change to fewer sharps or flats draws only the new signature, without naturals; a change to C major draws nothing at the change.
- **Ties are short arcs** — a tie is drawn as an arc out of one head and into the next, not as one curve between them (they may be far apart or on different lines).
- **Tuplets are drawn with their written value but no bracket or number.**
- **Printed accidentals are trusted for the whole part** as soon as one `<accidental>` element exists (decision N11); deciding per measure would handle files that mark only courtesy accidentals.
- **The sheet music is not printed or exported** — there is no picture or PDF of the page. Printing can now go through MuseScore's converter (the MusicXML export carries a tab staff), but nothing in the app does it yet.
- **Glyph positions are tuned for Segoe UI Symbol** — on a machine without it (not Windows) the clef falls back to a letter and the other music fonts in the list may sit a little off.

## Corrections (`src/tabsolver/musicxml_edit.py`, `src/tabapp/corrections.py`)

- **No note can be added where nothing sounds** — turning a rest into a note, or adding a note in an empty beat, needs a rhythm decision; today only chord notes can be added (`add_note`).
- **No rhythm edits** — note values, dots, ties, tuplets and bar lines are not edited; that needs a notation program.
- **On a file that declares its octave, the clef change moves the tab** — `set_clef` on a part with a `<transpose>` (every MusicXML export has one): switching between Treble and Treble 8vb moves the tab by an octave, because the `<transpose>` and not the clef sets the octave. The clef hint is not shown there (`clef_hint` is `null`); Undo brings the old tab back.
- **One key and one clef for the whole part** — `set_key` and `set_clef` replace every key and staff-1 clef; a key or clef change in the middle of a piece cannot be made or kept.
- **No per-staff clefs** — `set_clef` sets staff 1 only; other staves keep theirs.
- **No double sharps or flats from the popover** — they are read, drawn and kept, but only ♯ ♭ ♮ and None can be set.
- **A chord head's replacement takes its length** — deleting the first note of a chord whose next member has another length gives that member the deleted note's length, type and dots (`_promote`), so time does not shift; the member's own length is lost.
- **Keys and accidentals per staff in the drawing** — the sheet music (`src/tabapp/notation.py`) takes the key per measure from staff 1, while the corrector reads keys per staff and from the attributes before each note; they agree for one key per piece, which is what corrections write.
- **The sheet music can disagree with a file's stored pitch** — where a file's `<alter>` contradicts its signs (a tie's sharp not carried on, a scanner slip), the corrector leaves the stored pitch (C1) and the drawing shows the signs; flagging such notes would help the player find them.

- **A stale reply from another window keeps the popover on its id** — after a stale reply caused by another window's correction (same document), an open popover keeps its note id; closing it on any stale reply would be safer.

## Window (`src/tabapp/desktop.py`)

- **`save_dialog` builds the export twice** (once for the name, once to write); add a name-only helper in `Session`.

## Build (`packaging/`)

- **Not code-signed** — SmartScreen warns on first run; sign `TabSolver.exe`.
- **`build.ps1` argument quoting** — a path argument ending in a backslash (`"C:\out\"`) is not quoted safely when passed on to the exe's self-tests.
- **Not verified by hand**: double-clicking the exe shows no console; the icon at 16 px (draws 3–4 staff lines at small sizes, by design); the timeout/`taskkill` branch of `build.ps1`.

## Tests (`tests/`)

- **Two timing-dependent hand-off tests** — `test_a_scan_finishing_during_start` and `test_a_scan_finishing_during_load` (`tests/app/test_session_external.py`) rely on the fake scan finishing inside a 2-second delayed conversion; on a slow machine the order can flip. Hold the conversion with an event until the scan has finished.
- **Weak page checks for the correction lock and the one-dialog rule** — the asset tests only look for words in the JavaScript functions (`tests/app/test_session_external.py`, `tests/app/test_web_assets.py`); a browser-driven test would pin the behaviour.
- **Suite time** — about 2 minutes for about 1570 tests (it was 50 s for 1100); the scan tests are the slowest (`python -m pytest --durations=15`).
- **Regex gaps in the page asset tests** — `tests/app/test_web_assets.py` checks HTML and JS with regular expressions (attribute order, one tag per match); a reformatted file can slip past or fail them without a real change.
- **Possible flake**: `test_stalled_client_times_out_and_does_not_block_others` (`tests/app/test_server.py`) relies on `threading.active_count`; the close-versus-start scan race tests are not deterministic; two parallel scan requests are untested.
- **Two scan tests switch off the test safety nets** — `tests/app/test_scan.py` and `tests/app/test_session_scan.py` call `monkeypatch.undo()`, which also undoes the autouse fixtures (`TABSOLVER_HOME`, temp folder, no-window and no-message-box guards) for the rest of that test. Nothing writes to the real data folder today, but undo only the one patch instead.
- **The curved-page settings were tuned on one photo** — `CURVED_PAGE` in `src/tabapp/scan.py` (`maxSlopeDiff=0.3`, `maxFilamentRotation=0.5`, `gapThreshold=1.2`) were found by trying values on the owner's photo; the clean test page reads identically with them, but no other bent page was tried. The second reading is chosen only by counting staves without a clef; a reading with more clefs but worse notes would still win. There is no automated test with a real bent page (the photo is of a published book and is not in the repo).
- **Straightening the picture before scanning was tried and gave nothing** — the owner asked for it on 2026-11-26; see ruling S10 in `docs/DECISIONS.md`. A simple up-and-down shift of Audiveris' own black-and-white picture along the staff lines it traced read no better than the second reading. A real attempt would warp the original grey photo in two directions and enlarge it at the same time, which needs an image library in the app (none is bundled today), and should first be tried on a photo that is large enough (staff lines 20 pixels apart or more).
- **A bar Audiveris fails to write out is only reported** — "Error visiting Measure{#N}" in its log becomes the notice "The scanner could not write out bar N…" (`ScanReport.lost_measures`). The one known cause (a hairpin on a chord without a time position) is avoided by `NO_HAIRPINS`; other causes would still lose the bar.
- **No automated test with a real multi-image JPEG** — the salvage run is tested only with the fake engine's `preview` mode (`tests/app/fake_audiveris.py`); the owner's photo is not in the repo.
- **The linked-staff test text is written four times** — the notation-plus-TAB-staff attributes are built in `tests/test_musicxml_tab_fold.py`, `tests/test_musicxml_tab_staff.py`, `tests/app/test_export.py` and `tests/app/test_session_edit.py`; one builder in `tests/helpers.py` would do.
- **Skipped on Windows**: the symlink case of `test_static_file_must_resolve_inside_web_dir`.
- **Missing tests**: preset reach values and the top-fret boundary of `positions`; `Score.of` sorting and two grace notes at one onset; capo in `shape_cost`, unison de-duplication, `move_cost` partial overlap; `ascii_tab` with a unison, an over-long measure, a `!` line per block; `tab-solver` `--frets`/`--capo` overrides, unknown `--instrument`, malformed `--pin`; `setup_logging(debug=True)` and handler swap; `data_dir` `APPDATA`/home fallbacks; unnormalised custom tuning text, `build()` with an unknown preset; projects with an empty name or extreme pin values.
- **Tidiness**: imports in the middle of `tests/test_shapes.py`; a comment between a decorator and its function in `tests/app/test_export.py`; the file-filter test hard-codes its count and a helper is defined after use in `tests/app/test_desktop.py`; `test_selftest_accepts_a_file_argument` (`tests/app/test_selftest.py`) passes a missing file, so it proves parsing but not opening.
