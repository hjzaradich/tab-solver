# Architecture

Tab Solver is two Python packages and one web page:

- `tabsolver` (`src/tabsolver/`): the solver library and the `tab-solver` command line.
  Standard library only. Knows nothing about windows, servers, scanners or project files.
- `tabapp` (`src/tabapp/`): the desktop app around it. One `Session` object holds all
  state; a local HTTP server and a pywebview window bridge are two doors into it.
- The page (`src/tabapp/web/`): plain HTML, CSS and JavaScript modules, no build step, no
  third-party code. It draws the JSON "view" it is given and sends commands back. It never
  decides anything about the music.

## Module diagram

```
                         ┌──────────────────────────── tabapp ────────────────────────────┐
  page (web/*.js)        │                                                                │
   api.js  fetch ───────►│ server.py ──┐                                                  │
                         │             ├──► session.py ──► tabsolver (solve, read, write) │
   pywebview.api ───────►│ desktop.py ─┘       │                                          │
   (native window only)  │   (Bridge)          ├──► viewmodel.py        the score view    │
                         │                     ├──► notation.py         the sheet music   │
                         │                     ├──► corrections.py      checks a fix      │
                         │                     ├──► instrument_config.py                  │
                         │                     ├──► project.py          .tabproj files    │
                         │                     ├──► scan.py ──► homr.exe, Audiveris.exe   │
                         │                     │                (separate programs)       │
                         │                     ├──► barcheck.py         bars that add up  │
                         │                     ├──► musescore.py ──► MuseScore4.exe (sep.) │
                         │                     ├──► settings.py         settings.json     │
                         │                     └──► resources.py        web/, samples/    │
                         │ __main__.py: start-up, browser/window mode, self-tests         │
                         │ applog.py: logs/app.log                                        │
                         └────────────────────────────────────────────────────────────────┘
  packaging/launcher.py ──► tabapp.__main__.main     (entry of the built TabSolver.exe)

  tabsolver:  pitch ◄─ instrument ◄─ shapes ◄─ cost ◄─ solver ◄─ render ◄─ cli
              render, musicxml, solver ◄─ compare
              score ◄─ shapes, solver, musicxml, render
              written ◄─ musicxml_edit ─► musicxml        (written ◄─ tabapp.notation too)
```

## Module map

### tabsolver

| Module | Responsibility |
| --- | --- |
| `src/tabsolver/pitch.py` | Pitch names ↔ MIDI numbers (`parse_pitch`, `pitch_name`, `pitch_letter`; sharps only). |
| `src/tabsolver/instrument.py` | `Instrument` (tuning, frets, capo, reach), `PRESETS`, `custom()`, and the reach geometry `fret_x`, `reach_limit`, `within_reach`. |
| `src/tabsolver/score.py` | `Note`, `Score` (sorted notes) and `moments()`, the points in time the solver walks. |
| `src/tabsolver/shapes.py` | `Placement`, `Shape`, `shapes_for` (every valid fingering of one moment, eight rules) and `why_unplayable`. |
| `src/tabsolver/cost.py` | `Weights`, `shape_cost`, `move_cost`, `shift_cost`. |
| `src/tabsolver/solver.py` | `solve()`: segments, forward/backward shortest path, `Flag`, `Alternative`, `Solution`. See [SOLVER.md](SOLVER.md). |
| `src/tabsolver/musicxml.py` | Reading one part of `.musicxml`/`.xml`/`.mxl` into a `Score` (a linked tab staff folded into the notes on load, timing, ties, octave shift), `read_part` (one walk for both readings), `read_notation` (the same part as printed: `WrittenNote`, `WrittenRest`, `WrittenMeasure`, `Notation`; same timing walk and note ids), `list_parts`, `to_plain_xml` (also says which parts had their tab staff folded, by index), `read_tab` (the string and fret numbers a file already carries), and `write_tab` (a copy with a TAB staff added below the part, tuned like the instrument with the capo, every placed note written again on it with its string and fret, and the octave the solver read the part in written into it; a part that is already tab gets the numbers on its own notes). Every unreadable file is a `ValueError` with a short message. |
| `src/tabsolver/written.py` | The engraving rules, pure: key-signature alterations, clefs and staff positions (diatonic steps), `printed_accidentals` (the signs a note needs, from its alteration) and `derive_alters` (the alterations, from the printed signs), per measure and per step and octave. Shared by `tabapp.notation` and `musicxml_edit`. |
| `src/tabsolver/musicxml_edit.py` | Corrections on a file: `set_key`, `set_clef`, `move_note`, `set_accidental`, `delete_note`, `add_note`. Each reads the written symbols, changes them, derives every alteration again, writes plain XML and returns an `EditResult` (exact old id → new id map, the id of a created note). The only module besides `musicxml.py` that touches XML; reuses its loading, walk and tie chains. |
| `src/tabsolver/render.py` | Text output: `ascii_tab`, `format_flags`, `format_beat`. |
| `src/tabsolver/cli.py` | The `tab-solver` command. `main()` returns 0, or 2 on a user error. |
| `src/tabsolver/compare.py` | How far the solver agrees with a tab known to be good: `compare` (a solution against a reference of string and fret numbers), `compare_file` (reads the file's own tab with `read_tab`, solves without it), `format_agreement`, and the `python -m tabsolver.compare` command. `main()` returns 0, or 2 on a user error. |

### tabapp

| Module | Responsibility |
| --- | --- |
| `src/tabapp/session.py` | `Session`: the whole app state behind one lock; open (MusicXML, project, scan), instrument changes, pins, corrections with undo/redo (`edit`, `undo`, `redo`), the MuseScore hand-off (`start_external_edit`, `external_status`, `load_external_edit`, `end_external_edit`), exports, the background scan. Every command returns the new `view()`. `SessionError` carries a message for the player. |
| `src/tabapp/corrections.py` | `parse_correction`: checks a correction request (`{"op": ...}`) and returns a `Correction` (which `musicxml_edit` function, its arguments, the log line, which note the page keeps selected). Pure. |
| `src/tabapp/viewmodel.py` | `build_score_view`: turns score + solution (+ the notation data) into the `score` part of the view (labels, moments, flags, titles, stats, hints, notehead data, extra rest/tie columns, signatures per measure, the bar-check sentence per column). Pure function. |
| `src/tabapp/notation.py` | `build_notation`: every drawing decision for the sheet music from a `Notation` (clef and its label, key-signature positions, staff positions, heads, stems and chord stems, flags, dots, accidentals, ties, rest rows, key/time per measure); `notation_layout` lays it onto the moments; the correction choices (`KEY_CHOICES` and their labels, `CLEFS`/`CLEF_CHOICES`, `clef_choice`). Pure functions, no I/O. |
| `src/tabapp/instrument_config.py` | `InstrumentConfig`: the player's instrument settings as plain JSON-friendly data; validation with player sentences (`check()`, called by `from_dict` and `build`; limits `FRETS_RANGE`, `REACH_RANGE`, `OCTAVE_RANGE`, `MAX_STRINGS`), `build()` to a solver `Instrument` (a custom tuning reads like a guitar); `PRESET_LABELS`, `preset_list()`. |
| `src/tabapp/project.py` | Reading and writing `.tabproj` files (format in [API.md](API.md#project-file-format)). |
| `src/tabapp/scan.py` | The two scanning programs. Shared: `engine_order` (which program reads a file, and the fallback), `first_reading` (runs `Attempt`s in that order), `run_scan` (one run of any program, with time limit), `kill_tree`, `progress_message`, `ENGINE_NAMES`, `ENGINE_CHOICES`. homr: `find_homr`, `homr_command`, `transcribe_homr`. Audiveris: `find_audiveris`, `audiveris_command`, `audiveris_export_command`, `transcribe` (a run, a second reading of a page that bends, the salvage run), `read_scan_output` (`ScanReport`). Knows nothing about the session. |
| `src/tabapp/barcheck.py` | `uneven_bars`: the bars of a part whose voices do not add up to the time signature, each with a sentence and whether probably only a rest is missing; `bar_hints`: the sentences for the Problems panel. Pure functions. Shown for scanned documents only. |
| `src/tabapp/musescore.py` | MuseScore Studio for the "Edit in MuseScore" hand-off: `find_musescore`, `convert_command` / `open_command`, `convert` (headless, time limit, process tree killed on timeout; success = exit 0 and a non-empty file), `launch` (the window, detached), `MUSESCORE_URL`. Knows nothing about the session. |
| `src/tabapp/server.py` | Local HTTP server: static page, JSON API (`ROUTES`), token and Host checks, `SessionError` → 400. |
| `src/tabapp/desktop.py` | pywebview window, the `Bridge` (native Open/Save dialogs, choose where homr, Audiveris or MuseScore is, open one of their three web pages), `window_selftest`. The only module that imports `webview`, and only inside functions. |
| `src/tabapp/__main__.py` | `python -m tabapp`: `parse_args`, `start_app`, window or browser mode, `--selftest`, `--window-selftest`. |
| `src/tabapp/settings.py` | `data_dir()` (where the app writes) and `Settings` (`settings.json`: homr, Audiveris and MuseScore paths, `scan_engine`, last instrument, `show_notation`). |
| `src/tabapp/applog.py` | `setup_logging`: one rotating `logs/app.log`. |
| `src/tabapp/resources.py` | Paths of the files shipped in the package (`web_dir()`, `sample_path()`), also in the frozen build. |
| `src/tabapp/web/index.html` | The page skeleton. Holds `{{TOKEN}}`, replaced by the server. |
| `src/tabapp/web/api.js` | Every request the page makes; the token; the bridge lookup. |
| `src/tabapp/web/app.js` | Behaviour: holds the latest view, runs commands one at a time (a queue), `render(view)` redraws everything; popover (with **Fix this note**), the Music section (clef, key, undo, redo), keyboard shortcuts, Problems panel, scan polling, scanner dialog, export menu, drag-and-drop, toasts. |
| `src/tabapp/web/tabview.js` | Draws the tab as SVG from `view.score` (layout only: columns, systems, fret numbers, flag marks); with the sheet music on, makes room for it and calls `notationview.js` on the same columns. |
| `src/tabapp/web/notationview.js` | Draws the notation staff of one system (clef, key and time signatures, noteheads, stems, flags, dots, accidentals, ledger lines, ties, rests) and reports how much room it needs. Pure drawing; imported only by `tabview.js`. |
| `src/tabapp/web/style.css` | All styles; colours are custom properties with a dark-mode set. |
| `src/tabapp/samples/study.musicxml` | The sample piece (same file as `tests/fixtures/study.musicxml`). |

### packaging

| File | Responsibility |
| --- | --- |
| `packaging/build.ps1` | Builds `dist\TabSolver\TabSolver.exe`, puts the licence and the third-party notices next to it, and runs both self-tests on it. |
| `packaging/third_party_notices.py` | Writes `THIRD-PARTY-NOTICES.txt` for a build: Python and every package inside it, with licence texts (standard library only). |
| `packaging/TabSolver.spec` | PyInstaller spec: one-folder, windowed, bundles `web/` and `samples/`, version info, icon. |
| `packaging/launcher.py` | Entry of the exe; logs a start-up crash (or writes `TabSolver-crash.txt`). |
| `packaging/make_icon.py` | Regenerates `packaging/icon.ico` (standard library only). |

## Walk-throughs

### A command from click to redraw (general shape)

1. A control in `index.html` has a listener wired in `wire()` (`src/tabapp/web/app.js`).
2. The listener calls `runCommand(task)`. Commands queue behind each other; while one runs,
   controls that would conflict are disabled (`syncDisabled`) and after 150 ms a busy
   indicator shows.
3. `task` calls `post(path, body)` in `src/tabapp/web/api.js` (adds `X-App-Token`), or a
   bridge method.
4. `_Handler._dispatch` (`src/tabapp/server.py`) checks Host and token, finds the route in
   `ROUTES`, reads the body and calls a `_cmd_*` method, which calls one `Session` method.
5. The `Session` method takes the lock, computes the new state completely, swaps it in, and
   returns `self.view()`. On failure it raises `SessionError` and nothing changes.
6. The reply goes back to `runCommand`, which calls `applyView(view)` → `render(view)`.
   `render` redraws header, instrument form, tab (`renderTab` in `tabview.js`), original
   page, Problems panel, status bar and scan banner. Notices become toasts. An error keeps
   the old view and shows the server's message in a toast.

### Opening a MusicXML file from the native window

| Step | Where |
| --- | --- |
| Click **Open…** | `openFile()` in `app.js`: `bridge()` exists, so `runCommand(() => api.open_dialog())` |
| pywebview calls Python on a worker thread | `Bridge.open_dialog` in `desktop.py` (wrapped by `_contained`) |
| Native dialog | `Bridge._dialog("OPEN", file_types=_OPEN_TYPES)` → `window.create_file_dialog` → `_first_path` |
| Open | `Session.open_path(path)` (takes the lock) → `_open_file` checks the suffix → `_load_music` |
| Read and solve, all-or-nothing | `to_plain_xml` → `work_dir/incoming.musicxml` (it returns the indexes of the parts whose tab staff it folded; a project's pins are cleared only when its part is one of them); `list_parts`; `read_score` (part 0, octave shift from the instrument); `_timed_solve` → `solve`; then `os.replace` to `work_dir/source.musicxml` and the new `_Loaded` is stored |
| Reply | `Session.view()` → `build_score_view`; pywebview hands the dict to JavaScript |
| Redraw | `bridgeView(result)` (turns `{"error"}` into a thrown Error) → `applyView` → `render` |

A failure at any step raises `SessionError("Cannot open <name>: <reason>")`, is logged with
its traceback, and the old document stays open.

### Pinning a note

| Step | Where |
| --- | --- |
| Click a fret number | `attachActivation` in `tabview.js` → `openPopover(note)` in `app.js` |
| Popover lists the note's flags and `alternatives` | `fillPopover`, `alternativeRow` (the cost text "+0.5"/"same" from `formatExtra`) |
| Click a row | `runCommand(() => post("/api/pin", {note_id, string, fret}))` |
| Server | `_cmd_pin` → `_json_fields("note_id", "string", "fret")` → `Session.pin` |
| Session | `_check_pin_input` (real ints), note exists, spot in `inst.positions(pitch)`; `_resolve({...pins, id: spot})` re-solves the whole piece with the pins |
| Redraw | `applyView` → `render`; `refreshPopover` refills the open popover from the new view |

Unpin is the same path through `POST /api/unpin` → `Session.unpin`.

### How a written note reaches the sheet music

When a piece opens (or the part changes), `Session._read` walks the part once with
`read_part` (`src/tabsolver/musicxml.py`); the same `PartReading` gives the `Score` and, in
`_read_notation`, the part as written (`WrittenNote`: step, alter, octave, note value,
voice, stem, printed accidental, ties, the bar it was read in) with the id of the `Note`
each belongs to. `build_notation` (`src/tabapp/notation.py`) decides everything drawable
(staff position on the clef, head, stem, where it ends and chord stem span, flags, dots and
their side, the accidental to show, tie side, rest rows, key and time per measure), and
`notation_layout` lays it onto the score's moments: rests and tie continuations join the
column at their onset (or a new `extra: true` column where no note starts), signatures go
on the first column of each bar, and the columns get their final order. That layout is
kept in `_Loaded.notation` (a failure is logged and leaves `None`; the tab never depends on
it). Octave and instrument changes keep it: it shows the file as written. On every view,
`build_score_view` (`src/tabapp/viewmodel.py`) only joins the layout with the placements
and numbers the columns (if that fails, the session logs it once and shows the tab
alone). On the page, `renderTab`
(`tabview.js`) keeps the extra columns only when `display.show_notation` is on, lays out
the shared columns (wider for accidentals and dots), and `drawNotation`
(`notationview.js`) draws each head at its column's x, so it sits exactly above its fret
number; the head is a button with the fret number's handler and label.

### Correcting a note

| Step | Where |
| --- | --- |
| Click a fret number or notehead, then **▲** (or ArrowUp in the popover) | `wireCorrections` / `onPopoverKey` in `app.js` (a held key acts once; `queueKey` lets one keyboard command wait) → `correctNote({op: "move", steps: 1})` → `runCommand` → `post("/api/edit", {op, steps, note_id, revision})` |
| Server | `_cmd_edit` → `Session.edit(body, revision=…)`; a stale revision is a `StaleError` (409) and the page fetches the state |
| Check | `parse_correction` (`src/tabapp/corrections.py`): exact keys, `steps` in -7/-1/1/7 → `Correction(move_note, …)`; the session refuses without a document, without `score.notation`, or for an unknown note id |
| Edit the file | `Correction.apply` → `move_note(source.musicxml, incoming.musicxml, part, note_id, steps)` (`src/tabsolver/musicxml_edit.py`): `_Edit` parses and walks the part, reads every element's written symbol and the key and clef in force where it stands (`_context`: the attributes before it, per staff), the printed accidentals (from the file, or `printed_accidentals` under the current keys) and the **baseline** (`derive_alters` on the symbols as they are); the edit moves the tie chain's `(step, octave)` and drops its sign; `finish` walks again, makes tie continuations of changed notes take their spelling, derives again, and `_write_note` writes only the notes the edit changed or whose alteration now differs from the baseline (a note it does not reach keeps its elements); the id map comes from the new tie chains, the file is written. An edit that would change nothing returns `changed=False` and writes nothing |
| All-or-nothing | `to_plain_xml` brings `incoming.musicxml` into the reader's normal form (in place); when that folds the shown part's tab staff, no pin is carried over, the focus is cleared and a notice says so. Then `Session._swap_in`: read `incoming.musicxml` (`read_part`), pins carried through `id_map` then `_fitting_pins`, solve, `_read_notation`; only then `os.replace` to `source.musicxml`, the old file text and pins go on the undo stack (≤ 50), redo is cleared, `revision` + 1 |
| Reply | `focus_note` = the note's new id; a notice when the sheet music is off (once per document); one log line `corrected: move note 12 by 1` |
| Redraw | `followFocus` moves the popover to `focus_note` (or closes it), then `applyView` → `render`; `refreshPopover` keeps focus on the button just used |

Undo and redo (`POST /api/undo`, `/api/redo`, Ctrl+Z / Ctrl+Y) write the snapshot's file text
to `incoming.musicxml` and go through the same `_swap_in`.

### Editing in MuseScore

For what the corrector cannot do (rhythm, notes where nothing sounds, bar lines).

| Step | Thread | Where |
| --- | --- | --- |
| Click **Edit in MuseScore…** (Music section) | browser main thread | `editInMuseScore` in `app.js`: `external.found` false → the MuseScore dialog; else `externalStarting` shows the banner at once (`external.starting_message`) and `runCommand` sends `POST /api/external/start`; polling starts from its reply |
| Prepare | HTTP thread, **lock held** | `Session.start_external_edit`: refuse after `close()`, without a document, without MuseScore (`find_musescore`); copy `source.musicxml` to `work_dir/musescore-N/start.musicxml` without its string and fret numbers (`strip_tab`, because MuseScore draws them as circled numbers); build both commands; `_ext_state = "starting"`, `_external` = a new `_External` |
| Convert | HTTP thread, **lock not held** | `_external_convert` → `musescore.convert([MuseScore4.exe, -o, "Tab Solver edit.mscz", start.musicxml])` (5–7 s; the process is registered so `close()` can kill it). Meanwhile every other command works and `GET /api/external` says `starting`: the page shows `Opening the piece in MuseScore…` |
| Open the window | HTTP thread, **lock held** | only if the same `_External` is still current: remember the file's modification time (`seen`), `musescore.launch([MuseScore4.exe, "Tab Solver edit.mscz"])` (detached), `state = "open"`, log `MuseScore opened on the piece (process N)` |
| The player edits and presses Ctrl+S in MuseScore | MuseScore | the `.mscz` is saved in place (it is a native MuseScore file, so there is no save dialog) |
| Notice the save | browser main thread, every 2 s | `pollExternal` → `GET /api/external` → `external_status()`: `changed` = the file's time differs from `seen` → `Saved changes are waiting.` next to **Load changes** |
| Click **Load changes** | HTTP thread | `load_external_edit`: refuse when not open or nothing changed; with the lock released convert the `.mscz` to `back-K.musicxml`; with the lock again `to_plain_xml` → `incoming.musicxml` → `_swap_in` (as a correction: all-or-nothing, the old file and pins on the undo stack, redo cleared, `revision` + 1) with no pins; the notice; `seen` = the time read before converting |
| Undo | | Ctrl+Z / **Undo** restores the music and pins from before the load, like any correction |
| Click **Done** (or **Done without loading**) | HTTP thread | `end_external_edit`: `state = "idle"`, the file is forgotten (the folder stays until `close()`); MuseScore is not touched; a save not yet loaded gives the notice `Changes saved in MuseScore were not loaded.` |

While the state is not `idle`, `edit`, `undo` and `redo` are refused (`_check_unlocked`,
`edits.locked`), so a load can never silently replace a correction made meanwhile. Opening
another piece (`_load_music` → `_end_external`, also a scan result) and a part change end
the hand-off, with the "not loaded" notice when a save was waiting. `close()` kills
running conversions but never MuseScore's window, and does not wait for it. A start, load
or end from a second client while a conversion runs is safe: the result is used only when
the `_External` it belongs to is still current, and a second load is refused.

### Scanning a PDF

| Step | Thread | Where |
| --- | --- | --- |
| Open a `.pdf` (dialog, or upload `POST /api/open` in a browser) | pywebview worker / HTTP thread | `Session.open_path` → `_open_file` sees a suffix in `SCAN_SUFFIXES` → `_start_scan` |
| Start | same, **lock held** | refuse after `close()` ("Tab Solver is closing.") or if a scan is running; `find_homr` and `find_audiveris`, then `engine_order(suffix, settings.scan_engine, found)` gives the programs to try, best first: Audiveris then homr for a PDF, homr then Audiveris for a picture, or only the one the setting names (none → "Scanning needs one of the free programs homr or Audiveris…" or "The scanner is set to always use …"); copy to `work_dir/scan-N/input.pdf`, and to `scan-N/homr/input.pdf` too when homr is in the list (homr writes next to its input); build one `Attempt` per program (`_audiveris_attempt`: the command from `audiveris_command`, the second-reading builder from the same function (`curved=True`) and the salvage builder from `audiveris_export_command`; `_homr_attempt`: `homr_command`); `scan.state = "running"`; start thread `scan-N` (`_scan_worker`, which calls `first_reading(attempts, on_fallback)`); if building a command or starting the thread fails, restore the idle state, remove `scan-N` and refuse ("The scanner could not be started: …"); return the view at once |
| Page follows the scan | browser main thread | `applyView` sees `running` → `startScanPolling` → `GET /api/scan` every second → `renderScan` updates the banner |
| Run homr (when it is the program to try) | `scan-N`, **lock not held** | `transcribe_homr` → `run_scan`: `Popen(homr --no-title scan-N/homr/input.<ext>)`; homr writes `input.musicxml` (and a `_teaser.png` picture, and a `.png` copy of a PDF page) next to its input, so `scan-N/homr` is the output folder. One run: no second reading, no salvage, an empty `ScanReport`. A page without music ends with exit code 1 and "No noteheads or clefs found" → `NoMusicError`. Unlike Audiveris, homr must also exit with code 0 (`run_scan(need_clean_exit=True)`): it writes one file per page as it goes, so after an error its files are only part of the piece → `ScanError("The scanner stopped before it had read the whole file.")`; no file and no "no music" line → `ScanError("homr stopped with an error.")` |
| Run Audiveris (when it is the program to try) | `scan-N`, **lock not held** | `transcribe` → `run_scan`: `Popen(Audiveris -batch -transcribe -export -output <out> -constant …indentations=false -constant …WedgesBuilder.minLengthLow=1000 -constant …minLengthHigh=1000 -- <input>)` with no console window (no movement splitting, no hairpins: see `NO_MOVEMENT_SPLIT`, `NO_HAIRPINS`); `on_start` → `_scan_started` stores the process (lock briefly) |
| Progress text | `scan-output` reader thread | every output line → the `on_output` closure bound to scan N (a late line from an older scan is ignored) → `_scan_output` → `progress_message` ("Reading the notes…") → `scan.message` (lock briefly) |
| Finish | `scan-N` | wait (limit 1800 s, then `kill_tree`); collect `*.mxl/*.musicxml/*.xml` below the output folder; none → `NoMusicError("The scanner did not find any music…" + up to 8 last output lines without stack traces)`, carrying every output line |
| Second reading | `scan-N`, **lock not held** | only when the first run's log says a staff has no readable clef (`ScanReport.clefless_staves > 0`: the staff lines bend, as in a photo of an open book, and the left of each row was lost): `on_retry` puts "Second try, for a curved page. " in front of the progress text, then a new process reads the page again into `scan-N/out-curved` with `CURVED_PAGE` (`audiveris_command(..., curved=True, sheets=<valid sheets, when some were invalid>)`). Its result is used when it wrote music and left fewer staves without a clef; otherwise the first reading stands |
| Salvage | `scan-N`, **lock not held** | only when the second reading was not used and the first run's error log (`read_scan_output`) names valid and invalid sheets and `<out>/<stem>.omr` exists: another process `Audiveris -batch -export -sheets <valid> … -- <stem>.omr` (same limit, same `on_start`/`on_output`); if it fails too, the first error stands |
| Fallback | `scan-N`, **lock not held** | `first_reading`: when the first program raised `ScanError` (no music, took too long, could not start) and a second is in the list, `on_fallback` sets the progress text to "homr could not read this page. Trying Audiveris…" (or the other way round) and the second program runs as above. If it fails too, ITS error is the one shown. A program chosen in the Scanner dialog has no fallback. After `close()` nothing is started: `first_reading` asks `stopped()` (the session's `_closed`) after every failure, because a program killed by `close()` "fails" too |
| Load | `scan-N`, **lock held** | `_load_music(files[0], kind="scan", original=input.pdf)`; notices from `_scan_notices`: the fallback ("homr could not read this page, so Audiveris read it instead."), several movements, skipped pages, a small picture (staff lines under 16 px apart), staves without a clef, bars the scanner failed to write out; `scan.state = "idle"` (or `"error"` with the message) |
| Page | browser main thread | the next poll sees "not running" → `getState()` → `render`; "Show scan" appears (`document.has_original`) and loads `GET /api/original` |

While the scanner runs the player can keep working on the open piece; opening another file
is allowed (the scan result replaces it when it arrives); a second scan is refused.
`Session.close()` sets `_closed`, kills the scanner's process tree (`taskkill /T /F`,
because `Audiveris.exe` is only a launcher for Java and `homr.exe` one for Python), joins the
thread (30 s), then removes the work folder. A second-reading or salvage process that
starts after `close()` is killed by `_scan_started`; the fallback program is not started at
all (`first_reading(stopped=...)`).

For a scanned document the score view also says which bars do not add up to their time
signature: `_read_notation` runs `barcheck.uneven_bars` on the part as printed and keeps the
result in `NotationLayout.uneven_bars`; `_score_view` passes it to `build_score_view` only
when `document.kind == "scan"`, which puts the sentence on the bar's columns
(`moments[].bar_check`) and `bar_hints` into `score.hints`; `drawMeasureNumber` in
`tabview.js` draws "≠" after the bar's number.

### Exporting from the native window

| Step | Where |
| --- | --- |
| **Export ▾** → choose a format | `exportAs(fmt)` in `app.js`: bridge present → `runCommand(() => api.save_dialog(fmt))` |
| Suggested name first | `Bridge.save_dialog` → `Session.export(fmt)` (raises "Open a piece first." before any dialog) |
| Native Save dialog | `_dialog("SAVE", save_filename=name, file_types=("Text (*.txt)", "All files (*.*)"))` |
| Write | `Session.export_to(fmt, path)` → `_build_export` → `write_bytes` |
| Reply | `{"saved": path}` → toast "Saved C:\…" |

`_build_export`: `musicxml` runs `write_tab` on `work_dir/source.musicxml` with the
instrument and the octave setting; `text` is name, instrument line, `ascii_tab`,
`format_flags`; `project` is `project_bytes(...)`. In a browser the menu sets a hidden link
to `GET /api/export?format=…&token=…` and clicks it.

## Threading model

| Thread | Runs | Notes |
| --- | --- | --- |
| Main | `main()`; in window mode `webview.start()` (the GUI loop must own the main thread); in browser mode `wait_for_quit()`: Ctrl+C with a console, a "Click OK to quit" message box without one (the windowed exe) | Returns when the window closes, on Ctrl+C or on OK; then `server.stop()` and `session.close()` |
| `tabapp-http` | `ThreadingHTTPServer.serve_forever` | One more daemon thread per request; a stalled client times out after 15 s |
| pywebview workers | `Bridge` methods | Native dialogs block only that worker |
| `scan-N` | `Session._scan_worker` | One at a time; daemon |
| `scan-output` | drains the scanner's stdout | Must read to the end, or the scanner blocks on a full pipe |
| HTTP or bridge thread, lock released | a MuseScore conversion (`Session._external_convert`) | 5–7 s; see [Editing in MuseScore](#editing-in-musescore) |

**The lock.** `Session._lock` is an `RLock` (re-entrant because `open_bytes` calls
`open_path`, which calls `view`). Every public `Session` method holds it for its whole
run, so commands from the HTTP threads and the bridge never interleave. The scan thread
takes it only for short updates and for loading the result, never while homr or Audiveris runs.
`close()` and `wait_for_scan()` join the scan thread outside the lock. The MuseScore
commands release the lock while MuseScore converts and take it again to use the result.

## Where state lives

| State | Place | Lifetime |
| --- | --- | --- |
| Open document, solution, pins, notices, scan state, MuseScore hand-off | `Session` fields (`_loaded`, `_pins`, `_notices`, `_scan_state`, `_ext_state`, `_external`) | One run |
| Correction history (file text and pins before each correction) | `Session._undo`, `_redo` (at most 50) | Until another document opens or the part changes |
| Session work folder | `%TEMP%\tabsolver-XXXX\` (`source.musicxml`, `scan-N\`, `upload\`, `musescore-N\`) | Removed by `Session.close()` |
| Settings (scanner and MuseScore paths, last instrument, show sheet music) | `%APPDATA%\TabSolver\settings.json` (`data_dir()`; `TABSOLVER_HOME` overrides) | Kept; a damaged file is renamed `settings.json.bad` |
| Log | `%APPDATA%\TabSolver\logs\app.log` (1 MB, 3 old copies) | Kept |
| Token, port | `AppServer` | One run |
| Page state (popover, open panels, busy) | variables at the top of `app.js` | Until the page reloads; the server state is the truth |
| Saved work | `.tabproj` files the player saves | Player's files |
