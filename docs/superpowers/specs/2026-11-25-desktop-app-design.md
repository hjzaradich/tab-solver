# Tab Solver desktop app — design

Date: 2026-11-25. Status: approved for build (owner chose the four headline options below; everything else is the builder's call and is recorded here so it can be revisited).

## What it is

A Windows desktop app that opens sheet music (MusicXML, or a scanned PDF/image), works out a playable string and fret for every note on a chosen fretted instrument, shows the result as tab, lets the player overrule any choice with a click, and exports the tab.

It sits on top of the `tabsolver` library (Plan 1, `docs/superpowers/plans/2026-11-21-solver.md`). The library does the musical thinking; the app is a shell around it.

## Decisions made by the owner

| Question | Decision |
| --- | --- |
| How is the window built? | A web page shown in a native window (pywebview). The same page also runs in an ordinary browser. |
| What can it open? | MusicXML (`.musicxml`, `.xml`, `.mxl`) and scans (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.bmp`). |
| How is it launched? | A packaged `TabSolver.exe` (PyInstaller). Running from source stays supported for development. |
| Is there an earlier spec? | No. The solver plan is the authority for solver behaviour. |

## Decisions made by the builder

1. **Two Python packages.** `tabsolver` stays dependency-free and knows nothing about the app. `tabapp` holds everything else. Nothing in `tabsolver` imports `tabapp`.
2. **All logic lives in Python; the page only draws.** The page receives one JSON document (the "view") describing everything on screen and sends small commands back. A bug in what is shown is almost always findable in Python, with pytest.
3. **One `Session` object is the app.** It owns the open document, the instrument, the pins and the last solution. The HTTP server and the native-window bridge are two thin doors into the same `Session`.
4. **Local HTTP server from the standard library.** `http.server.ThreadingHTTPServer` on `127.0.0.1`, random free port. It serves the page and a small JSON API. Every API call must carry a per-run secret token, so other web pages on the machine cannot drive it.
5. **File paths never travel over HTTP.** In a browser, files are uploaded as bytes and exports are downloads. In the native window, open and save use native dialogs through the pywebview bridge, which calls `Session` directly.
6. **Scanning is delegated to Audiveris**, a separate open-source program the user installs. The app runs it as a command-line process, picks up the MusicXML it writes, and continues as if that file had been opened. The app never bundles Audiveris (size, Java, AGPL licence). If Audiveris is missing the app says so, links to the download page and lets the user point at the executable.
7. **Scanner mistakes are not edited in the app (v1).** The player sees the scan next to the tab, and wrong notes are fixed in a notation editor (e.g. MuseScore) and reopened. The recognised MusicXML can be exported for that purpose.
8. **Pins are the only editing.** Clicking a fret number lists that note's alternatives with their extra cost. Choosing one pins the note; the piece is solved again around it.
9. **Project files.** `.tabproj` is one JSON file holding the MusicXML text, the instrument, the chosen part and the pins, so work can be resumed.
10. **Tab only, no standard notation rendering (v1).** The page draws tab as SVG with bar lines, beat-proportional spacing and note names on hover.
11. **onedir packaging.** `dist/TabSolver/TabSolver.exe` next to its support folder: starts faster and trips fewer antivirus false positives than a single-file exe.
12. **Solver speed.** The plan's exact search compares every shape with every shape of the previous moment. Real chordal pieces need the comparison grouped by hand position; the result must stay identical (same placements, same costs).

## Architecture

```
            ┌────────────────────── tabapp ──────────────────────┐
 page (JS)  │  server.py ─┐                                      │
  fetch ───►│             ├─► session.py ─► tabsolver (library)  │
 bridge ───►│  desktop.py ┘      │  ├─► viewmodel.py  (JSON view)│
            │                    │  ├─► project.py   (.tabproj)  │
            │                    │  └─► scan.py      (Audiveris) │
            │  settings.py (settings.json)   applog.py (app.log) │
            └────────────────────────────────────────────────────┘
```

| Module | Responsibility |
| --- | --- |
| `tabapp/settings.py` | Where the app keeps its data (`%APPDATA%\TabSolver`, or `TABSOLVER_HOME`), the `Settings` record, load/save. |
| `tabapp/applog.py` | Rotating log file `logs/app.log` in the data folder. |
| `tabapp/instrument_config.py` | `InstrumentConfig`: the user-editable description of an instrument, conversion to a solver `Instrument`. |
| `tabapp/viewmodel.py` | `build_view(...)`: turns score + solution into the JSON the page draws. Pure function. |
| `tabapp/project.py` | Read and write `.tabproj`. |
| `tabapp/scan.py` | Find Audiveris, run it, collect its output. |
| `tabapp/session.py` | `Session`: open, solve, pin, export, scan job. Thread-safe. |
| `tabapp/server.py` | HTTP: static files and the JSON API. |
| `tabapp/desktop.py` | pywebview window and the native-dialog bridge. |
| `tabapp/__main__.py` | Command line: desktop window, `--browser` mode, `--selftest`. |
| `tabapp/web/` | `index.html`, `style.css`, `api.js`, `tabview.js`, `app.js`. No build step, no third-party JS. |
| `tabapp/samples/study.musicxml` | Sample piece behind "Open the sample piece". |

## The view

`Session.view()` returns one JSON object. The page redraws from it after every command. Field list is fixed in the implementation plan (Task 2) and in `docs/API.md`.

## Behaviour rules

- A change of instrument, capo, reach, octave shift or part solves again at once.
- Pins that stop being valid after such a change (the note no longer exists on that string and fret) are dropped and reported, never silently kept and never a crash. A change of part drops all pins.
- Octave shift "auto" means: let the file decide, falling back to the instrument's default (guitar music is written an octave above where it sounds).
- An unplayable note keeps its place in the tab as a marked gap with its note name. Nothing is ever dropped or re-pitched.
- Opening a file that fails to read leaves the previous document open and shows the error.
- A scan runs in the background; the window stays responsive and shows progress text; only one scan runs at a time.
- Every error shown to the user is also written to the log with a traceback.

## Out of scope for v1

Editing notes, standard-notation rendering, audio playback, printing/PDF export, alternate fingering display, multiple documents at once, macOS/Linux packaging, automatic Audiveris installation.
