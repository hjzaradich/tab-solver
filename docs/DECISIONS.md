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

"The owner" in this log is the person the app was built for and who made its product
choices; the log was written while building, as a record for whoever maintains the code.

## The owner's choices (2026-11-25)

| # | Date | Choice | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| O1 | 2026-11-25 | The app is a web page in a native window (pywebview); the same page runs in a browser. | One UI technology, easy to test from Python, no GUI toolkit to learn. | High: the page and bridge would be rewritten for another toolkit; `Session` and the solver stay. |
| O2 | 2026-11-25 | It opens MusicXML **and** scanned PDFs/images (through optical music recognition). | Players mostly have paper or PDF scores. | Low to drop scanning (remove `scan.py` use); high to replace Audiveris with own recognition. |
| O3 | 2026-11-25 | It ships as a packaged Windows `.exe` (PyInstaller); running from source stays supported. | The owner should not need Python installed. | Medium: another packager means a new spec and self-test wiring. |
| O4 | 2026-11-25 | There was no earlier written spec. The solver plan is the authority on solver behaviour; the app design was written with the app plan from these answers. | — | — |
| O5 | 2026-11-25 | Audiveris 5.11.0 was installed on the build machine on 2026-11-25 with the owner's approval in chat, from the official GitHub release MSI, sha256 checked, at `C:\Program Files\Audiveris\Audiveris.exe`. | Needed to verify scanning for real. | None (it is not bundled). |
| O6 | 2026-11-25 | pywebview 6.x and PyInstaller 6.22.2 were installed (the owner chose both). | Needed for the window and the build. | — |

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

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| D1 | 2026-11-25 | Two packages: `tabsolver` (no dependencies, no knowledge of the app) and `tabapp`. Nothing in `tabsolver` imports `tabapp`. | The solver stays testable, reusable from the command line, and safe to change. | Low. |
| D2 | 2026-11-25 | All decisions about what is shown are made in Python; JavaScript draws the view and sends commands. | Bugs in what is shown are found and tested with pytest; there is no JS test runner. | Medium. A few formatting bits did creep into JS (see [OPEN-ITEMS.md](OPEN-ITEMS.md)). |
| D3 | 2026-11-25 | One `Session` object is the app, behind one re-entrant lock; every command is all-or-nothing and returns the whole view. | Simple reasoning about threads; a failed command never leaves half a state; the page has one redraw path. | High. |
| D4 | 2026-11-25 | Local HTTP server from the standard library on `127.0.0.1`, random port, per-run token on every `/api/` request, Host header checked. | No dependency; other web pages on the machine cannot drive the app (the token) or reach it through DNS rebinding (the Host check). | Medium. |
| D5 | 2026-11-25 | File paths never travel over HTTP. Browser: uploads and downloads. Window: native dialogs through the bridge, which hands paths straight to `Session`. | A local web page must not be able to read or write arbitrary files. | Low to keep; risky to relax. |
| D6 | 2026-11-25 | Scanning is delegated to Audiveris, a separate program the player installs; never bundled. | Size, Java runtime and its AGPL licence. | High to bundle (size, licence review). |
| D7 | 2026-11-25 | Scanner mistakes are not edited in the app; the player compares with **Show scan**, fixes the MusicXML in a notation editor and reopens it. Superseded for pitches by C1–C15 below (2026-11-26): key, clef and single notes are corrected in the app; rhythm still needs a notation program, which is now one click away (M1–M15). | An editor is a project of its own. | High (a note editor). |
| D8 | 2026-11-25 | Pins are the only editing of the tab (the solver's choices); corrections to the music itself came later (C1–C15): a click lists the note's alternatives with extra cost; choosing one pins it and the piece is solved again. | Keeps the solver in charge while letting the player overrule it. | — |
| D9 | 2026-11-25 | `.tabproj` is one JSON file with the MusicXML embedded, the instrument, the part and the pins; versioned (`version: 1`). | Work can be resumed without the original file. | Low: bump the version and keep reading v1. |
| D10 | 2026-11-25 | Tab only, drawn as SVG; no standard notation. Superseded by N1–N6 below: the sheet music can now be shown above the tab. | Scope. | High. |
| D11 | 2026-11-25 | One-folder PyInstaller build, windowed, no UPX, built outside OneDrive. | Starts faster and trips fewer antivirus false alarms than one-file; OneDrive locks build files. | Low. |
| D12 | 2026-11-25 | The solver passes group shapes by `(held key, hand position)`; the result is identical to the plain all-pairs search. The plan's "keep the cheapest, earliest on a tie" grouping was found **not** to be exact (near-ties after adding the move cost), so each group keeps its records (forward) or Pareto front (backward). Checked against an oracle on random scores. | Dense 48-bar piece went from 0.4–0.9 s to 0.31 s; a harder 96-bar piece from 5.8–10 s to 2.0 s. | Low: the plain loop is in `tests/test_solver_oracle.py`. |
| D13 | 2026-11-25 | Infinite and NaN costs from extreme weights are tolerated: the passes skip them exactly as the plain loop would never pick them. Old outcomes kept: `barre=inf` gives a NaN `total_cost`; `shift_count=inf` with no shift-free path flags `too_wide`. | Never crash on a weight experiment. | Low. |
| D14 | 2026-11-25 | Player-facing errors are `SessionError` (and `ScanError`) with plain sentences; a wrapped one (`_wrapped`) is logged once with its traceback, and the server or bridge adds one `INFO` line without a second traceback (see F-L). The MusicXML reader turns every way a file can be unreadable into a short `ValueError`; the session prefixes "Cannot open <name>: ". | The player gets a reason, the maintainer a traceback. | — |
| D15 | 2026-11-25 | A failed save of `settings.json` is logged and the change is kept for this run. A damaged settings file is set aside as `settings.json.bad`. | Settings are a convenience; never block the player. | — |
| D16 | 2026-11-25 | Scan files are copied into the session's work folder as `input<suffix>` (lower-cased known suffix only); uploads as `upload<suffix>`. | Audiveris decides the format by extension; the player's file name never reaches the disk. | — |
| D17 | 2026-11-25 | Opening another file during a scan is allowed; the scan result replaces whatever is open when it finishes. A second scan is refused. | The window stays useful during a slow scan. | Low. |
| D18 | 2026-11-25 | The HTTP server refuses address reuse (`allow_reuse_address = False`), times out stalled clients after 15 s, requires an exact `Content-Length`, caps JSON at 1 MB and uploads at 100 MB, accepts the token in the query only on the two download routes, and serves only plain file names directly inside `web/` (no `:`, `/`, `\`, leading `.`). | Review findings on the local server boundary. | — |
| D19 | 2026-11-25 | `packaging/launcher.py` imports the app inside its `try` and logs any start-up crash, falling back to `TabSolver-crash.txt` next to the exe. | A windowed exe has no console; a crash must leave a trace. | — |
| D20 | 2026-11-25 | Tests: app tests live in `tests/app/`; `pytest` puts `src` and `tests` on the path; `tests/app/conftest.py` redirects the data folder and temp folder into `tmp_path` and forbids real windows. | Tests run with no install and never touch the real data folder. | — |

## Rulings made while building

Rewritten from the build ledgers; rulings that were only about running the build (agent
models, task order, branch handling, review scheduling) are left out.

| Ruling | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| R3 | 2026-11-25 | An alternative's `extra_cost` is `max(0.0, round(total - best, 9))`, and the chosen spot is always listed first at exactly 0.0. | Forward+backward and the segment's best are float sums in different orders and differ in the last bits. | None. |
| R4 | 2026-11-25 | `tab-solver` returns exit code 2 for every user error (including `--tuning` with `--instrument`) instead of raising `SystemExit`; `cli.py` has an `if __name__ == "__main__"` guard so `python -m tabsolver.cli` works; examples use a temp folder, not `/tmp`. | Callable like a function from tests; works on Windows. | None. |
| R5 | 2026-11-25 | `.gitattributes` forces LF line endings; `.gitignore` ignores the build ledgers (`.superpowers/`), `build/`, `dist/` and `*.tab.musicxml`. | No CRLF churn on Windows. | None. |
| R7 | 2026-11-25 | The barre-span rule (rule 7) has a test that fails if the rule is removed, in addition to the plan's original test. | The plan's test alone was suspected of not exercising the rule. | One extra test. |
| R9 | 2026-11-25 | `ascii_tab` pads string labels to the widest label so columns stay aligned (capo/tunings can give `F#`); `render.format_beat` prints whole beats as integers and others with at most 3 decimals ("2.5", "1.333") and is reused by the app. | Readable text tab; one beat format everywhere. | None. |
| R10 | 2026-11-25 | A `held_note` flag keeps kind "unplayable" in the library, though its new note **is** placed (the held note gives way). The app titles it "Held note released" and counts it separately (`stats.released`); the command line and text export still say "cannot be played". | Keep the library's tested wording; fix the meaning where the player sees it most. | Wording only. |
| P2-R1 | 2026-11-25 | `tabapp/__main__.py` exposes `parse_args(argv)`, `start_app(args) -> (Session, AppServer)` and `wait_for_interrupt()`; tests patch `wait_for_interrupt`. | The plan's tests named them without defining them. | A rename. |
| P2-R2 | 2026-11-25 | `tabapp/server.py` exposes the route table as `ROUTES: dict[(method, path), handler name]`. | Readers and `tests/test_docs.py` can list the routes. | None. |
| P2-R5 | 2026-11-25 | Scan progress text comes from `progress_message()`, which maps Audiveris step lines to friendly text ("Reading the notes…"), instead of showing each raw output line. | Raw log columns are unreadable to a player. | Wording. |
| P2-R6 | 2026-11-25 | Flags are listed in piece order (a close call can come before an unplayable flag in an earlier moment); the plan's assumption that `flags[0]` is the unplayable one was the defect. | Matches the Problems panel. | None. |
| P2-R7 | 2026-11-25 | There is **no** `POST /api/scanner` route (the plan had one). The scanner location is set only through `Bridge.choose_scanner` in the window; in a browser the dialog says to use the desktop app or `AUDIVERIS_EXE`. | The design rule "file paths never travel over HTTP", and a route that stores the path of a program the app later **runs** is the riskiest thing the server could expose. | Browser-mode users cannot set the path from the page. |
| P2-R8 | 2026-11-25 | The scanner file filter is `"Programs (*.exe)"`, not the plan's `"Audiveris (Audiveris.exe;*.exe)"`, which pywebview rejects. Every filter string is checked against pywebview's own parser in a test. | The plan's string made "Choose location…" fail in the real window. | None. |
| UX | 2026-11-25 | A pinned note's popover offers only its pin; to choose another spot, unpin first. | Follows from the solver: a pin restricts the note to one spot, so its alternatives list has one entry. | Medium: compute alternatives as if unpinned. |

## Final fix wave (2026-11-25)

One pass of fixes after the final whole-branch review. That review read the source and the
packaging; the tests and the docs were reviewed separately. Every item and its test are in
`.superpowers/sdd/2026-11-25-desktop-app/final-fix-report.md` (a build ledger, not committed).

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| F-A | 2026-11-25 | Custom tunings are assumed to be guitar-family instruments, written an octave above where they sound: the app (`InstrumentConfig.build`) and `tab-solver --tuning` call `custom(..., written_octave_shift=-1)`. The library default of `custom()` stays 0. Octave "As written" (`--octave-shift 0`) covers instruments notated at pitch. | With Octave on Auto every custom tuning read guitar music an octave high and the tab was silently wrong. | Low: one argument in two callers. |
| F-B | 2026-11-25 | Out-of-range notes are dropped individually: at each moment the notes with no position on the instrument are flagged once (`out_of_range`, `note_ids` = just those) and taken out; the rest of the moment is solved as usual. | A chord with one bass note below the range lost its whole tab; the solver plan expected "every out-of-range note is flagged, the rest is tabbed". | Low: one block in `_solve_segments`. |
| F-E | 2026-11-25 | When the console-less exe falls back to the browser it blocks on a native message box ("Tab Solver is running in your web browser. Click OK to quit Tab Solver.", `ctypes` `MessageBoxW`; tkinter is not in the build) instead of waiting for a Ctrl+C that can never come. With a console, Ctrl+C as before. | The process otherwise ran until killed in Task Manager. | Low. |
| F-F | 2026-11-25 | Instrument settings are checked in one place, `InstrumentConfig.check()`, with sentences for the player ("Capo must be a whole number from 0 to 18."); frets 1–36, reach 2–12, octave -3–3, at most 12 strings. The solver's terse messages are kept for the command line. | The player saw "capo must be between 0 and frets - 1". The string cap keeps shape enumeration from freezing the app under the session lock. | Low. |
| F-K | 2026-11-25 | The "no scanner" message reads: "Scanning needs the free program Audiveris, which was not found on this computer. Install it, then try again. (Scanner… shows where Tab Solver looks.)" | The old text named a "Scanner settings" screen that does not exist. | Wording. |
| F-L | 2026-11-25 | The server and the bridge log a `SessionError` as one `INFO` line without a traceback; unexpected exceptions keep theirs. | Each wrapped error was logged two or three times with the same traceback. | Low. |
| F-H | 2026-11-25 | `document.revision` counts loaded documents; the page keys its scan preview on it. TIFF pages are `original_kind: "unsupported"` and the panel says so. | Two scans with one file name showed the first picture; WebView2 cannot draw TIFF. | Low. |
| F-P8 | 2026-11-25 | The scanner file filter stays `Programs (*.exe)` (see P2-R8). | pywebview rejects the plan's filter string. | None. |

## Scan fixes after the first phone photo (2026-11-25)

A phone photo of a printed page gave "The scanner did not find any music in this file."
Each cause was confirmed by running Audiveris 5.11 by hand.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| S1 | 2026-11-25 | Audiveris runs with `-constant org.audiveris.omr.sheet.ProcessingSwitches.indentations=false` (`NO_MOVEMENT_SPLIT` in `src/tabapp/scan.py`), so an indented system no longer starts a new movement. | Audiveris exported every movement of a page to the same file name; only the last survived (5 of 15 bars of the photo). | Low: one option. |
| S2 | 2026-11-25 | Salvage run: when the first run writes no music but its log names valid and invalid sheets and it saved `<stem>.omr`, `transcribe` runs `Audiveris -batch -export -sheets <valid> -- <stem>.omr` and the player is told how many pages were skipped. If that also fails, the first run's error is shown. | One sheet without staves (a JPEG's hidden preview picture, a PDF title page) aborts the whole book, though the good sheets were already transcribed and saved. | Low: `transcribe` falls back to `run_scan`. |
| S3 | 2026-11-25 | Quality notices come from the scanner's log (`read_scan_output`): staff lines under 16 pixels apart, staves without a recognised clef, skipped pages. The error text drops Java stack traces and repeats, keeps 8 lines, and adds a sentence when no staff lines were found. | A small or curved photo gave wrong pitches silently; the player could not tell a bad picture from a bad program. | Wording; the thresholds are first guesses. |

## The left of every row was missing (2026-11-26)

The owner reported that the scan of the same phone photo "cut off the leftmost part of each
row". Each cause was confirmed by running Audiveris 5.11 by hand and reading its `.omr` book.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| S4 | 2026-11-26 | Second reading: when the first run reports a staff without a readable clef, `transcribe` reads the page again in `<out>-curved` with `CURVED_PAGE` (`LinesRetriever.maxSlopeDiff=0.3`, `LinesRetriever.maxFilamentRotation=0.5`, `StaffProjector.gapThreshold=1.2`) and uses that result when it wrote music and left fewer staves without a clef. | The page bends near the book's spine. Audiveris' book showed the three staves starting at x = 155, 118 and 218 where the print starts near 35: it dropped the bent stretch of each staff line (slope limit 0.025), and with it the clef, the key and the first notes of each row. With the three values the staves start at 38, 26 and 15, the clef and time signature are read, and all 16 bars are found (two bar lines on the tilted right side needed the third value). 93 notes became 102. | Low: one tuple and one function. |
| S5 | 2026-11-26 | The looser settings are used only for that second reading, never for the first. | They were tuned on one photo; a flat scan must keep Audiveris' defaults. A missing clef is the sign that a staff was not followed to its left end. Cost: such a page takes two readings (about 60 s instead of 40). The clean test page reads identically with them. | Low. |
| S6 | 2026-11-26 | The second reading is given only the first run's valid sheets (`-sheets`), and when it is used the salvage run is skipped. | The second reading would otherwise fail on the hidden preview picture exactly as the first did; and the salvage run's result would be thrown away. | Low. |
| S7 | 2026-11-26 | Every Audiveris run sets `WedgesBuilder.minLengthLow` and `minLengthHigh` to 1000 (`NO_HAIRPINS`), so no crescendo or diminuendo hairpin is ever built. | With the time signature now read, Audiveris left a whole bar out of its file: `Error visiting Measure{#5}`, a `NullPointerException` in `PartwiseBuilder$WedgeIterators` for a hairpin on a chord without a time position. Tab has no use for hairpins. The clean test page reads identically. | Low: one tuple. |
| S8 | 2026-11-26 | `Error visiting Measure{#N}` in the log becomes the notice "The scanner could not write out bar N, so it is missing here." (`ScanReport.lost_measures`). | Other faults in Audiveris' export would drop a bar just as silently; the bar numbers after it are unchanged, so the gap can be named. | Low. |
| S9 | 2026-11-26 | Tried and not adopted: doubling the picture's size before scanning (the clef was then read as a bass clef without the looser settings, and more bar lines were missed with them); Audiveris' `fingerings` and `frets` switches (no difference); a lower `StaffProjector.barThreshold` (found a bar line that is not there). | Measured on the owner's photo. | n/a |
| S10 | 2026-11-26 | Tried and not adopted: straightening the picture before scanning (the owner's suggestion). A script took Audiveris' own black-and-white picture and staff-line points from the second reading's `.omr` book (`sheet#1/BINARY.png`, `<staff><lines><line><point>` in `sheet#1/sheet#1.xml`), moved every pixel column up or down so each staff's middle became level (natural spline through the points, shifts blended between staves), and scanned the result. | The picture looked right (staves level, largest shift 29 pixels) but read no better than the second reading of the bent picture: 15 bars and 95 notes with normal settings (first clef read as an octave-lower treble clef, no key), 17 bars and 103 notes with the looser bar-line setting (one bar line that is not there), against 16 bars and 102 notes. Blending pixels while shifting made it much worse (66 notes, wrong clefs): the staff lines are 1 to 2 pixels thick. What limits this photo is its size (1255 x 945, staff lines 11 pixels apart), not the bend, which the second reading already follows. | n/a |

## A second scanner: homr (2026-11-27)

The owner asked whether scanning could be improved further, suggesting that bars which do
not add up to the time signature could be "some sign to look more carefully". Measured on
their phone photo (16 bars, 110 printed notes, read by eye from enlarged pieces of the
photo; a note counts as right when its bar, its start within the bar, its letter and its
octave match the print):

| | Audiveris 5.11 (second reading) | homr 0.7.1 |
| --- | --- | --- |
| Notes in the right place | 87 of 110 | 109 of 110 |
| Notes not in the print | 15 | 0 |
| Bars fully right | 13 of 16 | 15 of 16 |
| Key signature | 1 sharp (wrong) | 3 sharps (right) |
| Time | 45 to 60 s | 37 s |

homr's one miss was the last melody note of bar 6, read as part of the "f" printed under it;
it also gave two wrong accidentals (a B flat in bar 8, an F natural in bar 14), which the
count above ignores. Six Audiveris readings of the photo with different staff-line and
bar-line settings all got the same bars wrong in the same way, so reading again with the same
program does not help. On the synthetic test page both programs read all 8 notes.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| H1 | 2026-11-27 | homr is a second scanning program beside Audiveris, run as a separate process (`find_homr`, `homr_command`, `transcribe_homr` in `src/tabapp/scan.py`). | The measurement above. Running it as a program keeps `tabapp` free of its 450 MB of packages and models and of its AGPL-3.0 licence (the same arrangement as Audiveris). | Low: delete the three functions and the setting. |
| H2 | 2026-11-27 | The owner's choice: the app finds a homr the user installed ("like Audiveris"); it has no install button. homr lives in `%LOCALAPPDATA%\Programs\homr` (a Python environment; three commands in the README). | The app is for this computer. An install button would be about a day more work and the app's first download from the internet. | Medium: an installer in the app. |
| H3 | 2026-11-27 | With the setting on Automatic, homr reads pictures first and Audiveris reads PDFs first (`_AUTO_ORDER`, `engine_order`). | homr was far better on the photo and equal on the clean page. It reads one staff at a time and was tried on one single-page PDF only; Audiveris is built for whole scores. | Low: one dict. |
| H4 | 2026-11-27 | The other program is the fallback: when the first raises `ScanError`, the second reads the file (`first_reading`), a notice says so, and if both fail the error shown is the second one's. | A player with both installed should get the piece whenever either can read it. The last program tried is the one whose message the player reads. | Low. |
| H5 | 2026-11-27 | The setting **Read pages with** (Automatic / Always homr / Always Audiveris; `Settings.scan_engine`). A forced program has no fallback. | The order rests on one photo; the player must be able to overrule it, and to compare the two programs on a page. | Low. |
| H6 | 2026-11-27 | The choice travels over HTTP as `POST /api/scan-engine {"engine": …}`; a program's location still only through the bridge (`Bridge.choose_scanner(engine)`). `/api/scanner` stays unrouted. | The rule that no route takes a path (it would let a web page point the app at a program to run) is kept; one of three fixed words is harmless. | Low. |
| H7 | 2026-11-27 | homr gets its own copy of the page in `scan-N/homr/`, which is also its output folder; it is run with `--no-title`. | homr writes its result, a "teaser" picture and (for a PDF) a PNG next to its input. The title search costs seconds and the app shows the file name. | Low. |
| H8 | 2026-11-27 | Bars of a SCANNED piece that do not add up to the time signature are marked "≠" above the tab and named in the Problems panel (`src/tabapp/barcheck.py`, `moments[].bar_check`, `score.hints`). | The owner's idea, checked on their photo: in homr's reading it marks bar 6, the one bar with a missing note. Scans only, because a file from a notation program may leave a second voice unfinished on purpose. | Low: one module, one view key. |
| H9 | 2026-11-27 | A bar where a voice only stops early while every complete voice rests is named ("probably only a rest was not read") but not marked. | Printed music gives each voice its own rest and scanners often read one of the two: in homr's reading of the photo that was bars 8 and 16, where every note is right. Three marks of which one is real would teach the player to ignore them. | Low: `_rest_only`. |
| H10 | 2026-11-27 | The app never repairs a bar that does not add up. | A bar one beat short may lack a rest, a dot or a note; a wrong guess is harder to see than a marked bar. Same spirit as the solver's rule never to drop, move or re-pitch a note. | n/a |
| H11 | 2026-11-27 | Tried and not adopted: reading a page with both programs and keeping, per bar, the reading that adds up. | With 109 of 110 notes right, homr alone leaves little to gain on the one photo available, and aligning two readings whose bar counts differ is a project of its own. Listed in OPEN-ITEMS. | n/a |
| H12 | 2026-11-27 | No test finds a homr installed on the developer's computer: `_no_real_homr` in `tests/app/conftest.py` lets a session see only a homr a test configures. | homr reads pictures first, so the real program would otherwise run in every scan test of a picture. | Low. |

An independent review of the branch (a fresh reader of the diff, 2026-11-27) found the
cases behind H13 to H16; each fix has a test.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| H13 | 2026-11-27 | homr must exit with code 0 for its files to count (`run_scan(need_clean_exit=True)`); Audiveris is still judged by its files alone. | homr reads a PDF page by page and writes a file per page; when a later page fails it exits 1 with the earlier files in place. Judged by files, page 1 would open as the whole piece with no word of warning. Audiveris' exit codes are undocumented, and its salvage path relies on files written by a run that exited 1. | Low: one argument. |
| H14 | 2026-11-27 | A homr run that wrote nothing and did not say "No noteheads or clefs found" is reported as "homr stopped with an error.", and Python stack-trace lines are kept out of every error text (`_tail`). | Its model download runs before any page is read; offline, the player was told the file has no music, followed by raw traceback lines. | Low. |
| H15 | 2026-11-27 | After `close()` the fallback program is not started (`first_reading(stopped=...)`). | A program killed by `close()` looks like one that failed; the fallback then launched Audiveris (a Java launcher) during shutdown, to be killed a moment later. | Low. |
| H16 | 2026-11-27 | The bar check also leaves alone: two short neighbouring bars that together make one bar; bars that share their number with another bar; a voice holding only a whole-bar rest (it fills the bar whatever its written length); bars with notes that name no voice. | Each gave a "≠" on correctly read music: a bar split by a repeat sign, a mark that showed on both bars of one number (the page knows a bar by its number), a whole rest written with 4 quarters in 3/4, and two layers summed as one voice. | Low: `uneven_bars`. |

## Sheet music above the tab (2026-11-25)

The owner asked for "a setting where it shows the tab alongside the sheet music (not the
photo, but a recreated version from the scan)" and chose a staff drawn by the app directly
above each tab line, every note above its fret number, so scan mistakes are easy to spot.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| N1 | 2026-11-25 | The notation shows the file **as written**: the spelling, octave and clef in the MusicXML, whatever the Octave and instrument settings. It is a redrawing of the source, not of the solver's result. | Its job is checking the file (a scan) against the printed page. | Low. |
| N2 | 2026-11-25 | One staff per system with the clef of staff 1; notes of other staves of the part go on that staff by written pitch (ledger lines as needed); clef changes after the first are ignored; with no usable clef a treble clef is assumed, drawn muted and labelled "No clef in the file; treble clef assumed". A clef whose sign is not G, F or C (percussion, TAB) counts as no clef. | First version; guitar music has one staff. | Medium (multi-staff layout). |
| N3 | 2026-11-25 | Every decision is made in Python (`src/tabapp/notation.py`): staff position, head, stem, flags, dots, accidental, tie per note; rests and signatures per column. `notationview.js` only turns numbers into pixels. | The project rule (D2); everything shown is tested with pytest. | — |
| N4 | 2026-11-25 | Rests and tie continuations get their own `extra: true` columns where no note starts (an empty bar gets one from its whole-bar rest); the tab draws nothing there, and with the switch off the page leaves them out, so the tab is unchanged. Moment indexes (and `flags[].moment`) number the final list. | Bars keep their rhythm and an empty bar shows its rest; the tab stays as it was. | Low. |
| N5 | 2026-11-25 | The switch is `show_notation` in `settings.json`, part of the view (`display.show_notation`), changed only through `POST /api/display`. Default off. | Remembered between runs; one command, testable. | Low. |
| N6 | 2026-11-25 | Glyphs come from fonts already on Windows (`Segoe UI Symbol` first in the list), with simple fallbacks (a letter for the clef, drawn rests); whole and half rests, noteheads, stems, flags and ties are drawn as shapes. No font files are added. | No third-party files; Segoe UI Symbol has the musical-symbols block. | Low. |
| N7 | 2026-11-25 | The notes of a chord (same measure, onset, voice and value) share one stem: its direction comes from the file, else the voice rule, else the head furthest from the middle line (equally far: down); the head at the stem's root carries `stem_span` and `stem_to`, the others `null` and draw no stem or flags. Grace notes never share a stem: the solver gives each its own column (also in a grace chord). | Without it, a chord whose notes straddle the middle line drew stems both ways and one flag per note; grouping grace notes drew the second of two with no stem. | Low. |
| N8 | 2026-11-25 | Grace-note stems go up unless the file says otherwise (the brief's position rule would point a high grace note's stem down). | Printed music always puts grace-note stems up. | One line. |
| N9 | 2026-11-25 | Rests with `print-object="no"` are not read as rests: they are not printed. | Notation programs use them to fill voices; drawing them would show rests that are not on the page. | One line. |
| N10 | 2026-11-25 | Order of columns at one onset: an extra column holding a rest, then grace-note moments, then the main moment, then an extra column holding only tie continuations. A measure without any column passes its key change and time signature on to the next column. | The brief asked for a simple, deterministic rule; nothing is lost. | Low. |
| N11 | 2026-11-25 | Derived accidentals (files that print none): per measure and per (step, octave), starting from the key signature; a tie continuation gets no sign but its alteration is in force on its line for the rest of its bar (a plain F after an F♯ tied over the bar line shows a natural). A file that prints any `<accidental>` is followed exactly, for the whole part. Every element belongs to the bar it was read in (`measure_index` from the walk), not the bar its onset falls in: a grace note ending a bar has the next bar's start as its onset. | The usual engraving rule; scanners usually print what they read. | Low; per-bar trust is an open item. |
| N12 | 2026-11-25 | Key-signature positions come from Python per clef (`key_positions`): the treble pattern moved to the clef, except the tenor clef's sharps, which use their own pattern. A time signature, and a key change inside a system, are drawn in the lead of their measure, after the bar line. | Matches printed music; the page needs no clef knowledge. | Low. |
| N14 | 2026-11-25 | Everything about the sheet music that does not depend on the solver (the part as printed, every drawing decision, the extra columns and their order, signatures per column) is computed once when a document or part is loaded (`notation_layout`, kept in `_Loaded.notation`); `build_score_view` only joins it with the placements. Opening walks the part once for both the score and the notation (`read_part`). If the join fails, the session logs it once per document and shows the tab without the sheet music. | Review: the view cost columns × measures `Fraction` comparisons on every command (300 bars: 1.3 s per view). Now about 1.1× the view without notation, and opening adds about 0.17 s at 300 bars. | Low. |
| N15 | 2026-11-25 | Where a stem ends (`stem_to`), which side a dot (`dot_shift`) and a tie (`tie_side`) go, which rests are centred in their bar (`centered`) and the clef's small 8 (`ottava`, any sign) are decided in Python and sent in the view; a TAB or percussion clef is named in the label (`Tab clef in the file; treble clef used`). | The project rule (D2): the page computed these. | Low. |
| N13 | 2026-11-25 | Stems are 35 px (3.5 spaces) long but always reach the middle line, as in printed music. Between the staves: 34 px from the bottom line, 26 px below the lowest ledger line, 14 px below any other notation ink, whichever is most (plus room for stacked unplaced notes). | The brief's numbers; the extra rules keep down stems and unplaced names off the tab. | Low. |

## Correcting scanner mistakes (2026-11-26)

The owner wanted to fix scan mistakes inside the app: set the clef and key signature, move a
note, change its accidental, add or delete a note, with undo. A corrector, not a notation
editor: rhythm, bar lines and layout are not edited.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| C1 | 2026-11-26 | Corrections edit **written symbols** (a note's staff, written step and octave, printed accidental; the clef; the key signature) and derive the alterations again from them (`derive_alters` in `src/tabsolver/written.py`). **A correction never changes the pitch of a note it was not meant to change** (review, 2026-11-26): the alterations are derived twice, from the symbols before the edit (the baseline) and after it, and only the notes the edit changed and the notes whose derived alteration differs from the baseline are written; every other note keeps its elements exactly, even where its stored `<alter>` disagrees with the signs (a tie's sharp not carried into the next bar, a scanner slip). A written note states its symbol (`<accidental>` for a printed sign, `<alter>` only when not 0). Printed accidentals are the file's `<accidental>` elements when the part has any (as N11), else derived under the current keys; in such a file, writing one sign writes the derived signs of all notes too (no `<alter>` touched), since the readers then trust the file's signs. An accidental text with no name we know counts as the note's own alteration. Every test of an edit checks the sounding pitch of every note (`check_pitches`). | Printed music is symbols; fixing one symbol fixes every pitch that depends on it, as on paper, and nothing else. | Medium. |
| C2 | 2026-11-26 | XML is touched by two modules: `musicxml.py` (reading, `write_tab`) and `musicxml_edit.py` (corrections), which reuses the reader's loading, part selection, timing walk and tie chains. The engraving rules shared with the sheet music moved from `notation.py` to `src/tabsolver/written.py` (one implementation). | One walk, one set of rules: ids and pitches from an edited file agree with the reader by construction. | Low. |
| C3 | 2026-11-26 | One key signature and one staff-1 clef for the whole part: choosing one removes every other and puts the new one in an `<attributes>` at the very start of bar 1 (made there when the bar's first one stands later). The key and clef in force for a note are those of the attributes before it in document order: a key without a number for every staff, a numbered one for its staff; a clef for its staff (no number: staff 1). Changing the clef keeps every staff-1 note on its line or space under the clef in force where it stands (treble when there is none, or for a TAB/percussion clef). An accidental holds on its own staff only. Choosing the key or clef the piece already has (everywhere) changes nothing and adds no history; `set_key` keeps the first key's `<mode>` when the fifths stay, and drops `<mode>` and `<cancel>` when they change. | Scanners lose these for the whole page; mid-piece changes are rare in guitar music; a sign on one staff of a piano scan says nothing about the other. | Medium (OPEN-ITEMS). |
| C4 | 2026-11-26 | Delete never changes when anything else sounds: a lone note becomes a rest of the same length (keeping duration, voice, type, dots, staff, time-modification, and of its notations only slur and tuplet ends, which MusicXML allows on a rest); a chord member is removed and its slur/tuplet ends pass to the chord's first note; a chord's first note is removed and the next member takes its place, its length, type and dots and its slur/tuplet ends; a grace note is removed together with the other end of each slur or tuplet it starts or stops; ties of other notes that pointed at a removed element go too. Afterwards keyboard focus goes to the nearest remaining note in the column (by pitch), else the next column's first note, else the tab (`focus_note` with `focus_only`). | A deleted smudge must not shift the rest of the bar or leave a slur or tuplet half open; keyboard users keep their place. | Low. |
| C5 | 2026-11-26 | "Add note above/below" adds a chord note a third away with the note's duration, voice, type, dots, stem and staff, no accidental and no ties; refused on a grace note and when the chord already has a note on that line and octave. Moves stay within octaves 0–9. | A missed chord note is the common scan mistake; adding a note in time needs rhythm decisions. | Low. |
| C6 | 2026-11-26 | Every edit returns an exact id map (old id → new id or none), checked against `read_score` after every kind of edit; pins follow their notes through it (a deleted note's pin goes without a notice; pins that no longer fit go with the usual notice). When an edit joins two broken tie chains, two old ids map to one new id and **the pin of the lower old id wins** (the session walks the pins in id order). | Ids shift when notes are added or removed; pins and the page's selection must stay on the same note. | — |
| C7 | 2026-11-26 | Undo history is per session: up to 50 snapshots of the file text and pins (undo and redo), cleared when a document opens **or the part changes** (the pins kept belong to that part's notes); instrument changes keep it. A saved project holds the corrected music, not the history. | Small, exact, and the all-or-nothing command path is reused for undo and redo. | Low. |
| C8 | 2026-11-26 | `document.revision` rises with each correction, undo and redo; a new `document.original_revision` (the revision the document was opened at, for scans) keys the scan preview instead. | Keying the preview on `revision` would reload the scanned page the player is comparing with on every correction. | Low. |
| C9 | 2026-11-26 | The op is checked in its own module, `src/tabapp/corrections.py` (exact key sets; `That correction is not valid.`), which also decides the log line and which note the page keeps selected (`focus_note`). The "Turn on Show sheet music" hint is a session notice, once per document. | `session.py` keeps state and history only; what is shown stays in Python. | Low. |
| C10 | 2026-11-26 | `clef_choice` is `"other"` for any clef not in the three choices **and** when the file has no clef (the drawn treble is assumed), so choosing Treble writes the clef into the file. | The select must not claim the file says something it does not. | Wording. |
| C11 | 2026-11-26 | Keyboard corrections (arrows, Delete) and Ctrl+Z / Ctrl+Y ignore auto-repeat (`event.repeat`: a held key acts once) and queue behind a running command, at most one waiting (extras are dropped); a waiting one is dropped when another document opened meanwhile, and names the selected note and the revision when it runs. Buttons are refused while busy, and a disabled Undo/Redo does nothing. | Quick presses were lost (six Ctrl+Z, one undo); then a held arrow piled up one edit-and-solve per repeat and could push the start off the 50-entry history. | Low. |
| C12 | 2026-11-26 | With Octave on **Auto**, guitar music under "Treble" and "Treble, sounding an octave lower" sounds the same: Auto reads a plain treble clef as guitar music written an octave up, and an octave clef as sounding as written. The clef change moves the tab an octave only with an explicit Octave setting such as "As written". | Follows from F-A and the reader's `_shift`; checked on the real scan. | — |
| C13 | 2026-11-26 | Optimistic concurrency: the page sends `revision` (the `document.revision` it last drew) with pin, unpin, clear-pins, edit, undo, redo and the MuseScore load; a stale one is refused with `StaleError` (`The piece changed. Try again.`, HTTP **409**, so the page recognises it without reading the text) and changes nothing; the page then fetches the state. Python callers may leave it out (keyword `revision=None`: no check). `document.id` changes only when another document is loaded or the part changes (both raise the revision too, since every note id then means another note); the page closes the popover then. A correction that changes nothing keeps `focus_note` on its note (the popover stays). Flattening key or clef changes into one says so in a notice (`EditResult.replaced_key_changes`/`replaced_clef_changes`); a hand-over never gives a note a second slur or tuplet end it already has. | A scan result (or a MuseScore load) replaces the music under the lock while the page still shows the old piece: a note id from it would land on another note. | Low. |
| C14 | 2026-11-26 | `score.notation.clef_hint` (Python's sentence, shown under the Clef select) is set exactly when the instrument reads plain treble an octave down (every preset, custom tunings) and Octave is Auto. | C12 surprised the reviewer; the page now says it where the choice is made. | Wording. |
| C15 | 2026-11-26 | An unexpected error inside an edit is caught like a file that cannot be read: logged with its traceback, `That correction could not be made.`, `incoming.musicxml` removed, nothing changed. | The tab must survive a bug in the corrector. | — |

## Editing in MuseScore (2026-11-26)

For changes the corrector does not make (rhythm, notes where nothing sounds, bar lines) the
owner wanted one click to open the piece in MuseScore Studio and one click to bring it back.

Facts verified by running MuseScore Studio 4.7.7 on the build machine (2026-11-25), at
`C:\Program Files\MuseScore 4\bin\MuseScore4.exe`:

- Headless conversion works both ways in 5–7 s, exit code 0, nothing printed:
  `MuseScore4.exe -o out.mscz in.musicxml` and `MuseScore4.exe -o out.musicxml in.mscz`
  (also `.mxl`); the output format follows the output file's extension.
- A round trip of `tests/fixtures/study.musicxml` reads back with the same 15 notes and
  pitches (the opt-in test `tests/app/test_musescore_real.py` checks this; passed, 15 s).
- Conversion works while MuseScore's window is open on another file, without disturbing it.
- `MuseScore4.exe <file>` opens the window on the file and keeps running; it is started
  detached and never waited for.
- Not verified: what Ctrl+S does for a file opened as MusicXML (probably a "save as .mscz"
  dialog). M1 avoids the question.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| M1 | 2026-11-26 | MuseScore is handed a native `.mscz` (`<work dir>/musescore-N/Tab Solver edit.mscz`, converted headless first), never the MusicXML. | Ctrl+S saves a native file in place: no save dialog, no export step, no guessing where MuseScore puts it. | Low. |
| M2 | 2026-11-26 | Changes come back only when the player clicks **Load changes**; the app notices a save by the file's modification time (any change of it, so a clock set back cannot hide a save) and says `Saved changes are waiting.` | Loading on every save would replace the music under the player's feet (and clear pins) while they are still editing. | Low. |
| M3 | 2026-11-26 | A load is one entry in the corrections' undo history (`_swap_in`), and pins are cleared with a notice. | Undo must bring back the music from before the hand-off; note ids cannot be matched across an outside edit, so a kept pin could land on another note. | Medium (matching notes). |
| M4 | 2026-11-26 | The app never closes MuseScore: not on **Done**, not on another document, not on quit. Only the headless conversions it runs are killed (on close or timeout). | The player may have other scores open in it; closing it is their business. | Low. |
| M5 | 2026-11-26 | A conversion runs in the calling thread (HTTP or bridge worker) with the session lock released; the state is `starting` meanwhile and the error, if any, is the command's own reply. The result is used only if the same hand-off is still current. | Simpler than a background thread whose error would have to be stored for the page; the rest of the app stays usable for those seconds. | Low. |
| M6 | 2026-11-26 | No path ever arrives over HTTP: the four routes take none, the files are the session's own, and the MuseScore location is found or chosen through `Bridge.choose_musescore`; `open_external` allows exactly the two download pages. | As D5 and P2-R7. | — |
| M7 | 2026-11-26 | The hand-off stays open after a load (go back and forth); **Done**, opening another piece or closing the app end it. **Done** keeps the `musescore-N` folder until the app closes. | If MuseScore is still open on the file, deleting it would make the next Ctrl+S in MuseScore fail. | Low. |
| M8 | 2026-11-26 | The **Music** section now shows whenever a piece is open; its clef and key selects only when the piece can be corrected here (`score.notation`). | **Edit in MuseScore…** lives there and is useful even when the sheet music could not be read (that is when a notation program helps most). | Low. |
| M9 | 2026-11-26 | `_swap_in` lists the parts of the file it loads again and keeps them in `document.parts`. A MuseScore result with fewer parts than the part shown shows part 1, with a notice (M12). Snapshots keep the part, so undo brings it back. | A file from MuseScore (or an undo past one) may have other parts. | Low. |
| M10 | 2026-11-26 | While a hand-off is `starting` or `open` the piece cannot be corrected in Tab Solver: `edit`, `undo` and `redo` are refused (`edits.locked`, `edits.locked_reason`; the page disables the controls and ignores the shortcuts). Pins stay allowed. A part change ends the hand-off. | Review: a load replaced the whole piece with what MuseScore saved from the piece as it was at the start, so a correction made meanwhile was silently lost. | Low. |
| M11 | 2026-11-26 | When a hand-off ends with a save not yet loaded (**Done**, another piece, a scan result, a part change; not on closing), the notice `Changes saved in MuseScore were not loaded.`; the button says `Done without loading` meanwhile (`external.done_label`). | Review: a saved change vanished without a word. | Wording. |
| M12 | 2026-11-26 | Fewer parts in MuseScore's result: part 1 is loaded with `MuseScore's file has fewer parts; showing part 1.` instead of refusing. | Review: refusing left the player no way to load the edit. | Low. |
| M13 | 2026-11-26 | Any unexpected failure while starting puts the state back to `idle` (`MuseScore could not be opened.`, logged with its traceback). `launch` returns only the process id; `musescore._LAUNCHED` keeps the process objects of running windows (dropping one makes Python warn) and forgets ended ones. | Review: a non-`MuseScoreError` left the state stuck at `starting` for good. | Low. |
| M14 | 2026-11-26 | On Windows the `PATH` fallback of `find_musescore` and `find_audiveris` accepts only a `.exe` (`scan.which_program`). | Review: `shutil.which` also returns `.cmd`/`.bat` files and searches the current folder first, so a script next to the app could be run. | Low. |
| M15 | 2026-11-26 | The page shows the "Opening…" banner from its own in-flight start command and starts polling from the reply; **Edit in MuseScore…** is disabled while a hand-off is not idle; the Scanner and MuseScore dialogs close each other. | Review: the first poll could beat the start command and stop on `idle`, so the banner never showed. | Low. |

## Tab quality, measured (2026-12)

Why: [the design](superpowers/specs/2026-12-10-tab-quality-and-tab-staff-design.md) measured
the solver on a reference set of eight pieces with known-good tab
(`tests/reference/guitar`, `python -m tabsolver.compare`). Each change below is judged by
`tests/test_reference_tabs.py`.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| Q1 | 2026-12-10 | A rest of a quarter note or more, with nothing still ringing, frees the hand: the search starts a new segment there (`Weights.rest_reset = 1.0`; `math.inf` switches it off). `Moment.rest_before` carries the silence. | Finding F2: a phrase in fifth position, two bars of silence, then F E D C put the F on string 2 fret 6 instead of string 1 fret 1, because a shift cost the same after a long rest as with no time at all. The reference piece `after_rest.musicxml` went from 7 of 8 notes right to 8 of 8; no other piece's tab changed. | Low: one block in `_solve_segments` and one weight. |
| Q2 | 2026-12-10 | `Weights.shift_count` 3.0 → 1.0 and `shift_dist` 0.5 → 0.25: moving the hand costs 1.0 plus 0.25 per fret. | Finding F1: in bar 4 of Romanza the old numbers (3.0 + 0.5 per fret) made two easy shifts along one string look worse than three fretted notes high on the neck (G on string 3 fret 12, B on string 2 fret 12), so the open accompaniment notes were pushed to string 5 fret 10 and string 4 fret 9. With the rest rule in, the reference set went from 183 of 187 notes right to 187 of 187 (182 before the rest rule). Seven pairs of shift_count/shift_dist reach 187 of 187, each checked with `python -m tabsolver.compare tests/reference/guitar --weight shift_count=… --weight shift_dist=…`: 1.5/0.1, 1.0/0.25, 1.0/0.1, 0.75/0.25, 0.75/0.1, 0.5/0.25, 0.5/0.1. The set cannot choose between them. 1.0/0.25 was picked because its tab was also read by eye on seven runs and scales: it stays in position where 0.5/0.1 hops along one string (frets 2-5-9-14), and it fixes the B flat scale and the lick that 3.0/0.5 gets oddly high on the neck. The sample piece's tab and total cost do not change. | Low: two numbers in `Weights`; the expected counts in `tests/test_reference_tabs.py` move back (Romanza 4 wrong notes). |
| Q3 | 2026-12-10 | `Weights.close_call_margin` 0.5 → 0.15: a note is a close call only when its runner-up spot costs at most 0.15 more. | Finding F4: with 0.5 the reference set flagged 57 of its 187 notes, almost all notes where no player would hesitate (10 of the 12 notes of an open E minor pentatonic scale), which teaches the player to ignore the Problems panel. With 0.15 it flags 7 (Romanza 4; the C major, G major and E minor pentatonic scales 1 each) and still plays 187 of 187 notes right, because the margin only decides what is flagged, not what is chosen. The sample piece's one close call (bar 4, B on string 1 fret 7, runner-up +0.5) was itself a false alarm and goes with it: the README's command-line example loses that line, the app's view of the sample counts 0 close calls, and `docs/screenshot.png` is out of date (listed in `OPEN-ITEMS.md`). Tests of the close-call rule use a note whose runner-up is within 0.15 (B3, +0.1) or pass `Weights(close_call_margin=0.5)`. | Low: one number in `Weights`; the expected close-call counts in `tests/test_reference_tabs.py` move back. |

## A real tab staff (2026-12)

Why: [the design](superpowers/specs/2026-12-10-tab-quality-and-tab-staff-design.md), finding
F6: MuseScore and TuxGuitar write a guitar part as notation with the same notes again on a
TAB staff below it, and Tab Solver read every note twice.

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| T1 | 2026-12-10 | A linked tab staff is folded into the notes when a file is loaded (`_fold_tab_staves` in `musicxml.py`, run by `_load_tree`, so every reader, the corrector and `write_tab` see the folded file). Its notes, rests and directions go, its clef and staff details go, and each tab note's string and fret move to its partner, the staying note with the same start, written pitch and grace flag (two notes of one pitch pair in file order; a note with its own numbers keeps them). The part is left exactly as it was when it has only a tab staff, when the tab staff is above the notation, when it cannot be timed, when any tab note has no partner, when a staying note, a staying rest or a bar would change its time (tab written in the middle of a bar), or when the part's own octave would change: the shift `_shift(part, None, 0)` gives before the fold must equal the one after it (it catches a `<transpose>` numbered for the tab staff that is the part's first). That check cannot tell a part that says nothing about its octave from one that says 0: when the TAB clef is written before a treble-8vb notation clef, the part's first clef is the TAB clef before the fold, which says nothing about the octave, and the treble 8vb after it, which says the notes sound as written (0 both times for this check), so the part folds and a guitar then reads it at octave 0 where the unfolded file was read an octave down. The new reading is the better one, since the notation clef says so. Comparing the declared octave instead would stop an export from folding back when its first `<attributes>` has no clef. | Inside the app a note carries its own string and fret, so the tab staff only exists at the edges: folded in on load, written out on export. All or nothing per part, so the fold never drops or moves a note: when in doubt the part reads as it did before. | Low: one call in `_load` and the functions after it. |
| T2 | 2026-12-10 | A project whose part has a tab staff that is now folded opens with all its pins cleared and the notice "The pins of this project were cleared, because it was saved before Tab Solver read its tab staff." They are not translated to the new note ids. A tab staff folded in another part of the file leaves the pins alone (`to_plain_xml` returns the indexes of the folded parts). | The pins were made when the tab staff's copies counted as notes, so their ids now mean other notes. Such a project showed every note twice, so a pin worth keeping is unlikely to exist, and a pin on the wrong note is worse than none. A correction can also make the open part's tab staff a plain copy of the notes (moving its one odd note to match). The piece is then folded at once, and the pins are cleared for the same reason, with the notice "This change made the tab staff a copy of the notes, so each note is now read once." (plus "The pins were cleared, because they no longer pointed at the same notes." when there were pins); Undo brings back the piece and its pins. | Low: one condition in `Session._load_music` and one in `Session.edit`. |
| T3 | 2026-12-10 | The copy of the piece handed to MuseScore has every string and fret number taken off its notes (`strip_tab` in `musicxml.py`, called by `Session.start_external_edit`). Nothing else in the file changes. | MuseScore draws a `<string>` on an ordinary staff as a circled number on the note and throws the `<fret>` away. The working copy can carry those numbers (a file that came with a tab staff, or an export made by an older version), and the player goes to MuseScore to fix rhythm, so the page there should be clean. The numbers are not lost: the working copy keeps them, and the changes loaded back from MuseScore are read as before. | Low: one call in `start_external_edit`. |
| T4 | 2026-12-10 | The MusicXML export keeps the part as one part and gives it one more staff, a `TAB` staff below the others (`write_tab` in `musicxml.py`). Each bar's notes are written again there after the bar's own content, starting with a `<backup>` to the bar's start, each copy with its string and fret, its own voice and no stems, beams, accidentals or lyrics. The notes on the other staves carry no string or fret. A bar whose time unit changes after its first note is refused, with the message "the time unit changes inside bar N; a tab staff cannot be added". | One part with a notation staff and a tab staff is what MuseScore and TuxGuitar write and what MuseScore's own import tests use. A second part would be a second instrument (doubled playback, two names); tab only would lose the notation. Written after each bar's content, the tab staff is exactly what the loader folds back in (T1), so the app reads its own export as the same score and the same tab. | Medium: `write_tab` and the helpers after it. |
| T5 | 2026-12-10 | The tab staff's tuning is each open string's pitch plus the capo; no `<capo>` element is written. | Frets are counted from the capo, so a tuning raised by it makes every fret agree with its pitch in any program, whether or not it understands a capo. | Low: `_tuning`. |
| T6 | 2026-12-10 | The exported part says the octave the solver read it in. When the part says nothing (no `<transpose>` and no octave clef) or says something else, every `<transpose>` of the part is replaced by one with that octave, also when it is zero. No written note changes. | The frets are for that octave. This app reads a part that says nothing an octave down, MuseScore reads it as written, so without it the notes and the frets would disagree there; and an octave the player set by hand would be lost when the export is opened again. | Low: the end of `write_tab`. |
| T7 | 2026-12-10 | A note that could not be placed stays on its own staff and is left off the tab staff. When nothing else in its chord is placed, the tab staff gets a rest of its length (nothing for a grace note); when the chord's first note is the one left off, the next placed note takes its length. | No note is dropped from the score, and the tab staff never shows a fret that is not true. The rest keeps the tab staff's bars full. | Low: `_chord_on_tab`. |
| T8 | 2026-12-10 | A part that is still tab after loading (tab only, or a tab staff the fold left alone) gets no second tab staff: its own notes get the string and fret, as before this change. | Its notes are already on a tab staff; a second one would double them. | Low: one condition in `write_tab`. |
| T9 | 2026-12-10 | The export is checked against MuseScore by an opt-in round-trip test (`test_real_musescore_keeps_the_tab_staff` in `tests/app/test_musescore_real.py`): export, convert to `.mscz` with MuseScore's own converter, convert back to MusicXML, and `read_tab` of that file must equal the solution's strings and frets. The shape of the export was chosen from reading MuseScore's import code (versions 4.4.4 to 4.6.0), not from running it. State on 2026-12-10: the test has not been run, because MuseScore is not installed on the computer this was built on. | A converter round trip runs without a person and fails on the first note that changes; looking at MuseScore's window is still wanted once, and is listed in [OPEN-ITEMS.md](OPEN-ITEMS.md). Until the test has run, the README says the export is not yet checked. | Low: one test. |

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
- A chord that cannot be fingered (same string, too many fingers, too wide) leaves that
  moment's new notes unplaced; out-of-range notes are left out one by one (F-B).
- Weights are tuned on a small reference set (Q2), not on many players.
- `shapes_for` is about 60 % of solve time; the next optimisation is caching its
  pitch-level enumeration.

## Making the project public (2026-11-28)

| # | Date | Decision | Reason | Cost to reverse |
| --- | --- | --- | --- | --- |
| P1 | 2026-11-28 | The owner's choice: the code is under the MIT licence (`LICENSE`, `license` in `pyproject.toml`). | To share it freely. homr, Audiveris and MuseScore Studio have copyleft licences, but Tab Solver only starts them as separate programs the user installs and contains none of their code, so their terms do not reach it (the maintainer's reading, not legal advice). The only runtime dependency, pywebview, is BSD-licensed. | High once others have copies: a licence already granted cannot be taken back. |
| P2 | 2026-11-28 | The third-party notices of the built app are generated at build time into `dist\TabSolver\THIRD-PARTY-NOTICES.txt` (`packaging/third_party_notices.py`), not kept in the repository. | The repository contains no code by others; the built app does (Python, pywebview, pythonnet and seven more packages), and their licences ask for their notice in every copy. Generating from PyInstaller's own lists keeps the notices true to each build. | Low. |
| P3 | 2026-11-28 | GitHub runs the tests on Windows with Python 3.10 and 3.12 (`.github/workflows/tests.yml`), installing only pytest. | 3.10 is the oldest version the project claims (`requires-python`), and it is developed on 3.12; the suite needs nothing else. Its first run, on 2026-11-28, passed on both (3.10 had never been tried before). | Low. |
| P4 | 2026-11-28 | The build history stays as it is: this log, the to-do list and `docs/superpowers/` (the original plans). | A scan of every commit found no secret, no personal path and no third-party material; the documents explain why the code is the way it is. | Low to remove from the tip; the history would need rewriting. |

## Deliberately left out of v1

- Editing rhythm, bar lines or layout inside the app (pitches can be corrected: C1–C15;
  everything else through MuseScore: M1–M15); standard notation beyond the first version (N1–N13: no beams, slurs,
  articulations, dynamics, lyrics; see [OPEN-ITEMS.md](OPEN-ITEMS.md)); audio playback; printing or PDF export;
  showing fingerings beyond the hover text; several documents at once.
- macOS and Linux packaging (the code is mostly portable; `scan.kill_tree` and the build
  script are Windows-specific).
- Installing or bundling Audiveris or MuseScore; any network access by the app.
- Setting the scanner location over HTTP (P2-R7).
- An installer, code signing and automatic updates.
- Passing solver weights from the app or command line.
- A JavaScript test runner (the page is checked statically, by the window self-test and by
  hand).
- Licence: to be decided by the owner.
