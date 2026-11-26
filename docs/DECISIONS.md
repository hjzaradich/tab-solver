# Decisions

Why Tab Solver is built the way it is. Each entry: the decision, the reason, and what it
would cost to reverse. Newest information wins over the original plans.

History: the solver was planned on 2026-11-21 and the app on 2026-11-25; both were built on
2026-11-25. The original plans and the app design are kept, partly out of date, in
`docs/superpowers/` ([plans and design](superpowers/README.md)):
[solver plan](superpowers/plans/2026-11-21-solver.md),
[app plan](superpowers/plans/2026-11-25-desktop-app.md),
[app design](superpowers/specs/2026-11-25-desktop-app-design.md). Where they disagree with
the code, the code and the `docs/` folder are right.

## The owner's choices (2026-11-25)

| # | Choice | Reason | Cost to reverse |
| --- | --- | --- | --- |
| O1 | The app is a web page in a native window (pywebview); the same page runs in a browser. | One UI technology, easy to test from Python, no GUI toolkit to learn. | High: the page and bridge would be rewritten for another toolkit; `Session` and the solver stay. |
| O2 | It opens MusicXML **and** scanned PDFs/images (through optical music recognition). | Players mostly have paper or PDF scores. | Low to drop scanning (remove `scan.py` use); high to replace Audiveris with own recognition. |
| O3 | It ships as a packaged Windows `.exe` (PyInstaller); running from source stays supported. | The owner should not need Python installed. | Medium: another packager means a new spec and self-test wiring. |
| O4 | There was no earlier written spec. The solver plan is the authority on solver behaviour; the app design was written with the app plan from these answers. | — | — |
| O5 | Audiveris 5.11.0 was installed on the build machine on 2026-11-25 with the owner's approval in chat, from the official GitHub release MSI, sha256 checked, at `C:\Program Files\Audiveris\Audiveris.exe`. | Needed to verify scanning for real. | None (it is not bundled). |
| O6 | pywebview 6.x and PyInstaller 6.22.2 were installed (the owner chose both). | Needed for the window and the build. | — |

## Facts verified by running Audiveris 5.11.0

- `Audiveris.exe -batch -transcribe -export -output <dir> -- <file>` works from a Python
  subprocess with `CREATE_NO_WINDOW`; its output is captured on stdout (lines like
  `INFO  [page]   StepMonitoring 98   | MEASURES`); exit code 0; about 14 s for a one-staff page.
- Output lands directly in `<dir>`: `<stem>.mxl`, `<stem>.omr` and `<stem>-<timestamp>.log`.
  The `.mxl` holds `<stem>.xml` plus `META-INF/container.xml`. The part name is empty.
- The warning "collection of supported languages is empty" (text recognition) is harmless.
- The exit code is not documented, so success is judged by the files written.
- `Audiveris.exe` is a launcher for a Java process; killing only the launcher leaves Java
  running and holding the output pipe, hence `kill_tree` (`taskkill /T /F`).
- A synthetic page (`tests/fixtures/scan_page.png`: written C5 D5 E5 F5 | G4 A4 B4 C5) is read
  correctly; with the guitar's octave shift that is C4 … C4. The opt-in test
  `tests/app/test_scan_real.py` checks this (passed, about 10 s).

## Design decisions

| # | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- |
| D1 | Two packages: `tabsolver` (no dependencies, no knowledge of the app) and `tabapp`. Nothing in `tabsolver` imports `tabapp`. | The solver stays testable, reusable from the command line, and safe to change. | Low. |
| D2 | All decisions about what is shown are made in Python; JavaScript draws the view and sends commands. | Bugs in what is shown are found and tested with pytest; there is no JS test runner. | Medium. A few formatting bits did creep into JS (see [OPEN-ITEMS.md](OPEN-ITEMS.md)). |
| D3 | One `Session` object is the app, behind one re-entrant lock; every command is all-or-nothing and returns the whole view. | Simple reasoning about threads; a failed command never leaves half a state; the page has one redraw path. | High. |
| D4 | Local HTTP server from the standard library on `127.0.0.1`, random port, per-run token on every `/api/` request, Host header checked. | No dependency; other web pages on the machine cannot drive the app (the token) or reach it through DNS rebinding (the Host check). | Medium. |
| D5 | File paths never travel over HTTP. Browser: uploads and downloads. Window: native dialogs through the bridge, which hands paths straight to `Session`. | A local web page must not be able to read or write arbitrary files. | Low to keep; risky to relax. |
| D6 | Scanning is delegated to Audiveris, a separate program the player installs; never bundled. | Size, Java runtime and its AGPL licence. | High to bundle (size, licence review). |
| D7 | Scanner mistakes are not edited in the app; the player compares with **Show scan**, fixes the MusicXML in a notation editor and reopens it. | An editor is a project of its own. | High (a note editor). |
| D8 | Pins are the only editing: a click lists the note's alternatives with extra cost; choosing one pins it and the piece is solved again. | Keeps the solver in charge while letting the player overrule it. | — |
| D9 | `.tabproj` is one JSON file with the MusicXML embedded, the instrument, the part and the pins; versioned (`version: 1`). | Work can be resumed without the original file. | Low: bump the version and keep reading v1. |
| D10 | Tab only, drawn as SVG; no standard notation. | Scope. | High. |
| D11 | One-folder PyInstaller build, windowed, no UPX, built outside OneDrive. | Starts faster and trips fewer antivirus false alarms than one-file; OneDrive locks build files. | Low. |
| D12 | The solver passes group shapes by `(held key, hand position)`; the result is identical to the plain all-pairs search. The plan's "keep the cheapest, earliest on a tie" grouping was found **not** to be exact (near-ties after adding the move cost), so each group keeps its records (forward) or Pareto front (backward). Checked against an oracle on random scores. | Dense 48-bar piece went from 0.4–0.9 s to 0.31 s; a harder 96-bar piece from 5.8–10 s to 2.0 s. | Low: the plain loop is in `tests/test_solver_oracle.py`. |
| D13 | Infinite and NaN costs from extreme weights are tolerated: the passes skip them exactly as the plain loop would never pick them. Old outcomes kept: `barre=inf` gives a NaN `total_cost`; `shift_count=inf` with no shift-free path flags `too_wide`. | Never crash on a weight experiment. | Low. |
| D14 | Player-facing errors are `SessionError` (and `ScanError`) with plain sentences; each one is logged with its traceback. The MusicXML reader turns every way a file can be unreadable into a short `ValueError`; the session prefixes "Cannot open <name>: ". | The player gets a reason, the maintainer a traceback. | — |
| D15 | A failed save of `settings.json` is logged and the change is kept for this run. A damaged settings file is set aside as `settings.json.bad`. | Settings are a convenience; never block the player. | — |
| D16 | Scan files are copied into the session's work folder as `input<suffix>` (lower-cased known suffix only); uploads as `upload<suffix>`. | Audiveris decides the format by extension; the player's file name never reaches the disk. | — |
| D17 | Opening another file during a scan is allowed; the scan result replaces whatever is open when it finishes. A second scan is refused. | The window stays useful during a slow scan. | Low. |
| D18 | The HTTP server refuses address reuse (`allow_reuse_address = False`), times out stalled clients after 15 s, requires an exact `Content-Length`, caps JSON at 1 MB and uploads at 100 MB, accepts the token in the query only on the two download routes, and serves only plain file names directly inside `web/` (no `:`, `/`, `\`, leading `.`). | Review findings on the local server boundary. | — |
| D19 | `packaging/launcher.py` imports the app inside its `try` and logs any start-up crash, falling back to `TabSolver-crash.txt` next to the exe. | A windowed exe has no console; a crash must leave a trace. | — |
| D20 | Tests: app tests live in `tests/app/`; `pytest` puts `src` and `tests` on the path; `tests/app/conftest.py` redirects the data folder and temp folder into `tmp_path` and forbids real windows. | Tests run with no install and never touch the real data folder. | — |

## Rulings made while building

Rewritten from the build ledgers; rulings that were only about running the build (agent
models, task order, branch handling, review scheduling) are left out.

| Ruling | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- |
| R3 | An alternative's `extra_cost` is `max(0.0, round(total - best, 9))`, and the chosen spot is always listed first at exactly 0.0. | Forward+backward and the segment's best are float sums in different orders and differ in the last bits. | None. |
| R4 | `tab-solver` returns exit code 2 for every user error (including `--tuning` with `--instrument`) instead of raising `SystemExit`; `cli.py` has an `if __name__ == "__main__"` guard so `python -m tabsolver.cli` works; examples use a temp folder, not `/tmp`. | Callable like a function from tests; works on Windows. | None. |
| R5 | `.gitattributes` forces LF line endings; `.gitignore` ignores the build ledgers (`.superpowers/`), `build/`, `dist/` and `*.tab.musicxml`. | No CRLF churn on Windows. | None. |
| R7 | The barre-span rule (rule 7) has a test that fails if the rule is removed, in addition to the plan's original test. | The plan's test alone was suspected of not exercising the rule. | One extra test. |
| R9 | `ascii_tab` pads string labels to the widest label so columns stay aligned (capo/tunings can give `F#`); `render.format_beat` prints whole beats as integers and others with at most 3 decimals ("2.5", "1.333") and is reused by the app. | Readable text tab; one beat format everywhere. | None. |
| R10 | A `held_note` flag keeps kind "unplayable" in the library, though its new note **is** placed (the held note gives way). The app titles it "Held note released" and counts it separately (`stats.released`); the command line and text export still say "cannot be played". | Keep the library's tested wording; fix the meaning where the player sees it most. | Wording only. |
| P2-R1 | `tabapp/__main__.py` exposes `parse_args(argv)`, `start_app(args) -> (Session, AppServer)` and `wait_for_interrupt()`; tests patch `wait_for_interrupt`. | The plan's tests named them without defining them. | A rename. |
| P2-R2 | `tabapp/server.py` exposes the route table as `ROUTES: dict[(method, path), handler name]`. | Readers and `tests/test_docs.py` can list the routes. | None. |
| P2-R5 | Scan progress text comes from `progress_message()`, which maps Audiveris step lines to friendly text ("Reading the notes…"), instead of showing each raw output line. | Raw log columns are unreadable to a player. | Wording. |
| P2-R6 | Flags are listed in piece order (a close call can come before an unplayable flag in an earlier moment); the plan's assumption that `flags[0]` is the unplayable one was the defect. | Matches the Problems panel. | None. |
| P2-R7 | There is **no** `POST /api/scanner` route (the plan had one). The scanner location is set only through `Bridge.choose_scanner` in the window; in a browser the dialog says to use the desktop app or `AUDIVERIS_EXE`. | The design rule "file paths never travel over HTTP", and a route that stores the path of a program the app later **runs** is the riskiest thing the server could expose. | Browser-mode users cannot set the path from the page. |
| P2-R8 | The scanner file filter is `"Programs (*.exe)"`, not the plan's `"Audiveris (Audiveris.exe;*.exe)"`, which pywebview rejects. Every filter string is checked against pywebview's own parser in a test. | The plan's string made "Choose location…" fail in the real window. | None. |
| UX | A pinned note's popover offers only its pin; to choose another spot, unpin first. | Follows from the solver: a pin restricts the note to one spot, so its alternatives list has one entry. | Medium: compute alternatives as if unpinned. |

## Known simplifications (accepted for v1)

Details in [SOLVER.md](SOLVER.md#7-known-simplifications).

- Barres are index-finger only.
- An open string resets the hand position: moves to and from an all-open shape are free.
- Moments are note onsets only; releasing a note creates no moment.
- Cue notes are read as ordinary notes.
- A pin that is not a legal spot is reported as `same_string` by `why_unplayable` (in
  practice only two unison notes pinned to different spots reach that path; `solve` rejects
  illegal pins).
- At a `held_note` flag the new note is placed and the held note gives way.
- A pinned note's alternatives list holds only its pin.
- One unplayable note leaves its whole moment's new notes unplaced.
- Weights are first guesses, not tuned on real music.
- `shapes_for` is about 60 % of solve time; the next optimisation is caching its
  pitch-level enumeration.

## Deliberately left out of v1

- Editing notes; standard-notation rendering; audio playback; printing or PDF export;
  showing fingerings beyond the hover text; several documents at once.
- macOS and Linux packaging (the code is mostly portable; `scan.kill_tree` and the build
  script are Windows-specific).
- Installing or bundling Audiveris; any network access by the app.
- Setting the scanner location over HTTP (P2-R7).
- An installer, code signing and automatic updates.
- Passing solver weights from the app or command line.
- A JavaScript test runner (the page is checked statically, by the window self-test and by
  hand).
- Licence: to be decided by the owner.
