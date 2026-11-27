# Tab Solver — notes for coding agents

Windows desktop app that turns sheet music (MusicXML, or scans via homr or Audiveris) into tab.
Python 3.10 or newer syntax. Run `python -m pytest` before and after every change (about 2 minutes).

## Commands

```
python -m pytest                       # all tests; -m realscan / realhomr / realmusescore: real programs
python -m tabapp [FILE] [--browser] [--port N] [--no-open] [--debug]
python -m tabapp --selftest out.json   # headless end-to-end check
python -m tabsolver.cli tests/fixtures/study.musicxml -o out.musicxml
powershell -ExecutionPolicy Bypass -File packaging\build.ps1   # dist\TabSolver\TabSolver.exe
```

Without `pip install -e ".[app,dev]"`, set `PYTHONPATH=src` (pytest does not need it).

## Layout

- `src/tabsolver/` solver library + `tab-solver` CLI. Standard library only.
- `src/tabapp/` app: `session.py` (all state, one lock), `server.py` (HTTP, `ROUTES`),
  `desktop.py` (pywebview window, `Bridge`), `viewmodel.py` (score view), `notation.py` (sheet
  music), `corrections.py` (fixing scans), `scan.py` (homr, Audiveris), `barcheck.py`, `musescore.py`, …
- `src/tabapp/web/` page: `index.html`, `app.js`, `tabview.js`, `notationview.js`, `api.js`, `style.css`.
- `tests/` solver tests, `tests/app/` app tests, `tests/helpers.py` builders.
- `packaging/` PyInstaller spec, build script, launcher.

## Rules that must not be broken

- `tabsolver` has no runtime dependencies and never imports `tabapp`; it knows nothing
  about pages, scanners or project files.
- Pitches inside the library are sounding MIDI numbers (middle C = 60); only the MusicXML
  reader converts octaves. Only `musicxml.py` and `musicxml_edit.py` touch XML.
- String 1 = highest string = index 0 of `open_strings`. Frets in placements, pins, tab and
  output are relative to the capo; reach uses absolute frets. Fingers 0 open, 1–4.
- Never drop, move or re-pitch a note to make it fit; unplaceable notes stay, flagged.
- Deterministic output: ties go to `shapes_for` sort order. Keep
  `tests/test_solver_oracle.py` passing after any solver change.
- All decisions about what is shown are made in Python; JavaScript only draws and sends
  commands. No third-party JS, fonts or network requests; text goes into `textContent`.
- `webview` is imported only inside functions in `src/tabapp/desktop.py`.
- Server binds `127.0.0.1`; every `/api/` request needs the token and a local Host header.
  File paths never travel over HTTP (only the bridge handles paths).
- `SessionError` messages are plain sentences for the player; a wrapped one is logged once
  with its traceback (`_wrapped`). Commands are all-or-nothing.
- Commit messages end with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- Tests: no network, Audiveris, homr, pywebview or display; write only under `tmp_path`; close
  sessions, servers and files; unique test file base names; `encoding="utf-8"` always.
- Every module has a docstring; public functions have docstrings; non-obvious rules get a
  short WHY comment.

## Where to look

- `docs/ARCHITECTURE.md` module map, walk-throughs, threads, state.
- `docs/SOLVER.md` rules, cost formula, search, simplifications, tuning.
- `docs/API.md` routes, every view key, bridge, project format (kept complete by
  `tests/test_docs.py`).
- `docs/DEVELOPMENT.md` setup, testing conventions, "how do I…" recipes, UI checklist.
- `docs/TROUBLESHOOTING.md`, `docs/DECISIONS.md`, `docs/OPEN-ITEMS.md` (to-do list).
