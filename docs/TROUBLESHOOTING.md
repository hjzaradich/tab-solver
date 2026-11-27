# Troubleshooting

Each entry: **symptom**, the likely **cause**, and the **fix**. Start with the log (last
section) when the cause is unclear.

## Using the app

### The window does not open

- **Cause:** the native window uses Microsoft Edge WebView2. It ships with Windows 11 but can
  be missing or broken on older or trimmed systems. pywebview may also be missing when
  running from source.
- **What happens:** Tab Solver opens in your web browser instead. The log says
  `the app window could not be opened` with the reason.
- **Fix:** install the "Evergreen" WebView2 Runtime from Microsoft's WebView2 page, then
  start Tab Solver again. From source: `python -m pip install "pywebview>=6"`.
- **Note:** when the built exe falls back to the browser it also shows a small message box,
  "Tab Solver is running in your web browser. Click OK to quit Tab Solver." Tab Solver keeps
  running while that box is open; click **OK** when you are done (closing the browser tab
  alone does not stop it). Started from a terminal instead, it stops with Ctrl+C.

### The window is blank, or says "Tab Solver is not answering"

- **Cause:** the page cannot reach Tab Solver's local server: it stopped (crashed, or a second
  window outlived the first), or security software blocks connections to `127.0.0.1`.
- **Fix:** close the window and start Tab Solver again. If it keeps happening, look at the
  log for an error at start-up. Some firewalls or "web protection" features block local
  connections; allow `TabSolver.exe` (it only listens on `127.0.0.1`, never on the network).
- A message with a **Try again** button at start-up means the first request failed; try
  again, then restart.

### `TabSolver.exe` does nothing when double-clicked

- Look for `%APPDATA%\TabSolver\logs\app.log` (a line `Tab Solver could not start` with
  details) or a file `TabSolver-crash.txt` next to the exe (when even the log could not be
  written).
- Make sure the whole `TabSolver` folder was copied, not just the exe.

### Windows SmartScreen or antivirus blocks the exe

- **Cause:** the exe is new and not code-signed, so Windows does not recognise it. Packed
  Python apps sometimes trigger antivirus false alarms.
- **Fix:** SmartScreen: click **More info** → **Run anyway** (only for a copy you built or got
  from someone you trust). Antivirus: restore the file from quarantine and add the
  `TabSolver` folder as an exception. The build already avoids UPX packing and the single-file
  mode, the usual triggers. A lasting fix is code signing (see
  [OPEN-ITEMS.md](OPEN-ITEMS.md)).

### "Port 8765 is already in use"

- **Cause:** `--port` asked for a port another program (or another Tab Solver) holds.
- **Fix:** leave out `--port` (any free port is used) or pick another number.

## Opening and scanning

### "Scanning needs one of the free programs homr or Audiveris, and neither was found on this computer."

- **Cause:** neither program is installed, or neither is where Tab Solver looks.
- **Where it looks for homr**, in order: the location chosen in **Scanner…**; the environment
  variable `HOMR_EXE`; `%LOCALAPPDATA%\Programs\homr\Scripts\homr.exe` (where the README's
  commands put it); `%USERPROFILE%\.local\bin\homr.exe` (where `uv tool install` puts it);
  `homr` on the `PATH`.
- **Where it looks for Audiveris**, in order: the location chosen in **Scanner…**; the
  environment variable `AUDIVERIS_EXE`; `%ProgramFiles%\Audiveris\Audiveris.exe`;
  `%ProgramFiles(x86)%\Audiveris\Audiveris.exe`;
  `%LOCALAPPDATA%\Programs\Audiveris\Audiveris.exe`; `Audiveris` on the `PATH`.
- **Fix:** install one of them (the README's Scanning section has homr's three commands and
  Audiveris' download page). If a program is somewhere else, in the app window open
  **Scanner…** → **Choose location…** next to it and pick `homr.exe` or `Audiveris.exe`. In
  browser mode that button is not available: set `HOMR_EXE` or `AUDIVERIS_EXE` to the full
  path and restart Tab Solver. The **Scanner…** dialog shows "homr found" / "Audiveris found"
  when it works.

### "The scanner is set to always use homr (or Audiveris), which was not found on this computer."

- **Cause:** **Scanner…** → **Read pages with** names one program, and that program is not
  installed (or was removed, or moved).
- **Fix:** set **Read pages with** back to **Automatic**, which uses whichever program is
  there, or install the program it names.

### "homr could not read this page, so Audiveris read it instead." (or the other way round)

- **Cause:** with **Read pages with** on **Automatic**, the program that normally reads this
  kind of file failed (found no music, took longer than 30 minutes, or could not start), so
  the other one read it. This is a notice, not an error: the piece is open.
- **What to check:** `app.log` has the line "homr could not read the page (…); trying
  Audiveris" with the reason. If homr fails on every picture, run
  `"%LOCALAPPDATA%\Programs\homr\Scripts\homr.exe" --init` in a terminal: it downloads
  homr's model files if they are missing. homr needs them, and a first scan without them
  tries to download about 150 MB while the banner says "Reading the page…".

### A bar number has "≠" after it, or the Problems panel says bars "do not add up"

- **Cause:** in a scanned piece, the notes and rests the scanner read in that bar do not
  fill it (hover over the number: "Bar 6: a voice adds up to 3 beats, not 4."). A note or a
  rest was probably missed, or a note's length misread.
- **Fix:** **Show scan** and compare the bar with the page. A missing note can be added with
  the tools under "Fixing scanner mistakes" when another note sounds at that moment;
  otherwise use **Edit in MuseScore…**. The mark goes away when the bar adds up again.
- "In bar 8 a voice stops early where the other one rests. Probably only a rest was not
  read" names bars that are not marked: printed music gives each voice its own rest and
  scanners often read one of the two, so the tab is probably right there. A note missing at
  the very end of that voice would look the same, so glance at those bars too.
- The check is made for scans only. It leaves alone a short first or last bar (a pickup),
  two short neighbours that together make one bar (a bar split by a repeat sign), bars that
  share their number with another bar, and bars with notes that name no voice. A bar that
  holds only rests has no column in the tab, so its "≠" shows only with **Show sheet music**
  on. The check cannot see a wrong pitch or a note missing from inside a chord. The rules
  are in `src/tabapp/barcheck.py`.

### "The scanner stopped before it had read the whole file." / "homr stopped with an error."

- **Cause:** homr ended with an error. The first message means it had already written part
  of the piece (the first pages of a PDF, say); Tab Solver does not open a part as if it were
  the whole. The second means it wrote nothing and did not say the page has no music: most
  often its model files are missing and could not be downloaded. The lines under the message
  are homr's own last output lines (without Python stack traces); `app.log` has them all.
- **Fix:** for a PDF, scan the pages with music one at a time, or set **Scanner…** → **Read
  pages with** to **Automatic** or **Always Audiveris**. For missing model files run
  `"%LOCALAPPDATA%\Programs\homr\Scripts\homr.exe" --init` once while online.

### "Editing in MuseScore needs the free program MuseScore Studio, which was not found on this computer."

- **Cause:** MuseScore Studio is not installed, or not where Tab Solver looks.
- **Where it looks**, in order: the location chosen with **Choose location…** in the
  MuseScore dialog; the environment variable `MUSESCORE_EXE`;
  `%ProgramFiles%\MuseScore 4\bin\MuseScore4.exe`;
  `%ProgramFiles%\MuseScore Studio 4\bin\MuseScore4.exe`;
  `%ProgramFiles%\MuseScore 3\bin\MuseScore3.exe`;
  `%LOCALAPPDATA%\Programs\MuseScore 4\bin\MuseScore4.exe`; `MuseScore4`, `MuseScore3` or
  `mscore` on the `PATH`.
- **Fix:** install it from <https://musescore.org/download>. If it is somewhere else, in the
  app window click **Edit in MuseScore…** → **Choose location…** and pick `MuseScore4.exe`;
  in browser mode set `MUSESCORE_EXE` to its full path and restart Tab Solver.

### "No saved changes were found. In MuseScore press Ctrl+S, then try again."

- **Cause:** **Load changes** was clicked, but the file MuseScore is editing has not been
  saved since Tab Solver wrote it (or since the last load).
- **Fix:** in MuseScore's window press **Ctrl+S** (not "Save as", not "Export": those write
  another file Tab Solver does not watch). Within two seconds the banner says
  "Saved changes are waiting."; then click **Load changes**.

### "The piece is open in MuseScore. Load your changes or click Done before correcting it here."

- **Cause:** while MuseScore has the piece, Tab Solver's own fixes (clef, key, Fix this note,
  Undo, Redo) are paused: loading MuseScore's file would otherwise throw them away.
- **Fix:** click **Load changes** (if you saved in MuseScore) and then **Done**, or **Done**
  alone. Pins can be set at any time.

### "Changes saved in MuseScore were not loaded."

- **Cause:** the hand-off ended (**Done without loading**, another piece opened, a scan
  finished, the part changed) while a save in MuseScore had not been loaded.
- **Fix:** click **Edit in MuseScore…** again: it opens the piece as it is in Tab Solver, so
  redo the change there, or in MuseScore use **File → Export** to keep your saved version as
  MusicXML and open that in Tab Solver.
- **Closing Tab Solver removes the hand-off file.** If MuseScore is still open on "Tab Solver
  edit", its next Ctrl+S cannot save in place (MuseScore may ask where to save). Close
  MuseScore first, or save from MuseScore under a name of your own.

### MuseScore opened, but shows an empty or wrong score

- On its first run MuseScore shows welcome dialogs first; close them, the piece is in a tab
  named "Tab Solver edit".
- If MuseScore was already open, the piece may open as another tab in that window (not checked by hand).
- If the tab is not "Tab Solver edit" you are editing another score; Tab Solver only reads
  back "Tab Solver edit". Click **Done**, then **Edit in MuseScore…** again.
- If the score itself is wrong, the log (`app.log`) says whether the conversion failed
  ("MuseScore conversion to … failed"); `python -m pytest -m realmusescore -v` checks a round
  trip with your MuseScore.

### "The scanner did not find any music in this file."

- **Cause:** the scanning program could not recognise staves: a photo at an angle or in poor
  light, low resolution, handwriting, very small print, or a page that is not music. The lines
  under the message are the program's own last output lines (without Java stack traces) and
  may name the problem. "It could not find staff lines: the picture may be too small, blurred
  or tilted." means Audiveris found no staff at all; "No noteheads or clefs found" is homr
  saying the same. With both programs installed and **Read pages with** on **Automatic**,
  this message means both failed, and the lines are from the one tried last.
- **Fix:** scan at 300 dpi, black and white or greyscale, straight and flat; crop to the
  music; try one page at a time. If Audiveris itself works but recognises nothing, so will
  Tab Solver. You can open the page in Audiveris directly to see what it makes of it.
- A file with several pages or pictures where only some have no music (a title page, a
  page of text, the small preview picture some phones hide inside a JPEG) is not refused:
  those pages are skipped ("1 page had no readable music and was skipped.").

### A scan of a phone photo gives wrong or missing notes

A phone photo is usually smaller and less flat than a scan. **homr** reads such photos much
better than Audiveris (109 against 87 of 110 notes on the one photo both were tried on), so
install it if you scan photos; see the README. When Audiveris reads a photo, Tab Solver says
after the scan what it noticed in Audiveris' log (homr's log has nothing of the kind):

- **"This picture is small: its staff lines are about N pixels apart…"** Audiveris works best
  with about 20 pixels between staff lines; below 16 it misreads clefs, keys and pitches.
- **"The scanner could not read the clef on N staves…"** Without a clef every pitch on that
  staff can be wrong (usually because the picture is small, blurred or curved at the left).
- **"N pages had no readable music and were skipped."** Those pages or hidden pictures had
  no staves; the rest was read.
- **"The scanner could not write out bar N, so it is missing here."** Audiveris read the bar
  but failed while writing it (a fault inside Audiveris); the bars after it keep their
  numbers. Add the notes by hand, or use **Edit in MuseScore…**.

### The left part of every row is missing from a scan

- **Cause:** in a photo of an open book the staff lines bend near the spine. Audiveris then
  follows each line only from where it becomes straight, so the clef, the key signature and
  the first notes of every row are lost (and "could not read the clef" is reported).
- **What Tab Solver does:** when a first reading misses a clef it reads the page a second
  time with looser staff-line settings (the banner says "Second try, for a curved page.")
  and keeps that result when it finds more clefs. This doubles the scan time for such
  pages; flat scans are read once, with Audiveris' normal settings. `app.log` says which
  reading was used ("using the second reading" / "the second reading was no better").
- **If rows are still cut:** the bend is too strong. Press the book flat, photograph from
  further away and zoom in, or scan the page. The settings are `CURVED_PAGE` in
  `src/tabapp/scan.py`.

**Fix:** lay the page flat and photograph it straight on, filling the frame, in good even
light; better, use a phone scanning app or a flatbed scanner at 300 dpi. A PDF or MusicXML
of the piece (from the publisher, MuseScore or IMSLP) is better than any photo.

### A scan takes very long or never ends

- **Cause:** Audiveris is slow on large or multi-page PDFs (minutes per page are possible).
  Tab Solver stops it after 30 minutes ("The scanner took too long and was stopped.").
- **Fix:** scan one page at a time. To stop a scan now, close Tab Solver: it stops Audiveris
  and every process it started. If a `java.exe` belonging to Audiveris stays behind (for
  example after Tab Solver was killed), end it in Task Manager.

### Scan results look wrong

Scanners make mistakes (wrong rhythms, missed accidentals). Use **Show scan** to compare,
and switch on **Show sheet music**: the staff above the tab is redrawn from what the
scanner read, so a misread note, rhythm or accidental shows up next to the printed page.
Fix pitches in Tab Solver (README, "Fixing scanner mistakes": key and clef in the **Music**
section, single notes under **Fix this note**). Rhythm and bar lines: export MusicXML, fix
it in a notation program such as MuseScore, and open the fixed file.

### Every F, C and G sounds a semitone flat after a scan

The scanner lost the key signature (A major, three sharps, here). Choose the key in **Key
signature** (Music section of the left panel): every note printed without a sign then takes
the key's sharp or flat, and notes printed with a natural stay natural. If only a few notes
are wrong, fix those with **Fix this note** instead. Ctrl+Z undoes.

### A correction is refused

The message says why: "That chord already has this note." (add a note to another line),
"A note cannot be added to a grace note.", "That note cannot go any lower/higher.",
"This piece cannot be corrected here." (the sheet music of the piece could not be read; see
"The sheet music does not appear" below). "The piece changed. Try again." means the music
changed after the page last drew it (a scan finished, or changes were loaded from
MuseScore): the page redraws the new music; click the note again.

### The sheet music has no clef or key signature, or the wrong one

The staff shows the file as written. A grey treble clef (its tooltip says "No clef in the
file; treble clef assumed") means the file has no clef: in a scan, the scanner did not
recognise it (a notice after the scan says so too). A missing or wrong key signature, or
missing time signature, likewise means the scanner did not read it; the notes are then often
spelled or placed wrongly too. Set the clef and key signature in the **Music** section
(every note keeps its place on the staff), or scan a sharper, larger picture. Clef changes
after the first clef are not drawn (the first clef is used for the whole piece); choosing a
clef replaces them all.

### The sheet music does not appear

**Show sheet music** is on but only the tab is drawn: the printed form of the part could not
be read (the tab does not need it). The log (`%APPDATA%\TabSolver\logs\app.log`) has a line
"the sheet music of part N could not be read" with the details.

### Trying a real scan by hand

1. Install Audiveris or homr (above).
2. From source, `python -m pytest -m realscan -v` (Audiveris) and
   `python -m pytest -m realhomr -v` (homr) run the real scan tests on
   `tests/fixtures/scan_page.png` (each expects 8 notes C4 D4 E4 F4 G3 A3 B3 C4).
3. In the app, open a clean one-page PDF of simple guitar music, wait for the banner to go,
   then **Show scan** and compare note by note.

### A file will not open ("Cannot open …: …")

The text after the colon is the reason: `not valid XML`, `not a valid compressed MusicXML
file`, `score-timewise MusicXML is not supported; export as score-partwise`, `the file has no
parts.`, `this file type is not supported.` and so on. Re-export the file from your notation
program as MusicXML (uncompressed `.musicxml` is safest). The previous piece stays open.

## The tab

### Everything is flagged out of range

- **Cause:** the octave was read wrongly (a part written for another instrument, or a file
  without octave information), or the instrument is wrong (a guitar part on a bass).
- **Fix:** change **Octave** in the Instrument panel ("Down 1 octave", "Up 1 octave"), or pick
  the right instrument. The hint above the Problems list appears when more than half the notes
  are out of range.

### The tab is an octave off with a Custom tuning

- **Cause:** a custom tuning is read like a guitar: with Octave on Auto the music is assumed
  to be written an octave above where it sounds. That is wrong for an instrument whose music
  is written at pitch (a ukulele or mandolin part, say): its notes come out an octave too low.
  A file whose clef carries no octave information can also be read in the wrong octave.
- **Fix:** for music written at pitch choose **Octave** → "As written"; otherwise try
  "Up 1 octave" / "Down 1 octave" until the tab sits where you expect.

### A pin vanished

- **Cause:** after a change of instrument, tuning, capo, frets or octave the pinned note no
  longer sounds at that string and fret, so the pin was removed (a message says
  "Removed N pins that no longer fit."). Changing the **Part** removes all pins, because note
  numbers belong to a part. A project opened with a different instrument drops pins the same
  way.
- **Fix:** pin the note again in its new place.

### I cannot pick another place for a pinned note

A pinned note only lists its pin. Click **Unpin**, then click the note again.

### A note is marked "Held note released" but has a number

That is expected: the new note is played, and the note that was still ringing has to be let
go early. The command line and the text export call this "cannot be played".

### Settings are wrong or the app keeps choosing a strange instrument

Delete `%APPDATA%\TabSolver\settings.json` (Tab Solver must be closed). Defaults return.

## The log

- Location: `%APPDATA%\TabSolver\logs\app.log`. Older logs: `app.log.1` … `app.log.3`
  (each up to 1 MB). From source with `TABSOLVER_HOME` set, it is under that folder instead.
- Each line: `time LEVEL logger: message`, e.g.

  ```
  2026-11-25 18:40:02,113 INFO tabapp: Tab Solver 0.1.0 starting (frozen=True, python 3.12.10)
  2026-11-25 18:40:05,871 INFO tabapp: opened Sample study.musicxml: 15 notes, 2 flags, solved in 3 ms
  ```

- The start-up line (`Tab Solver … starting`) and any start-up error (for example a file
  given at start that could not be opened, which also appears as a message in the window)
  are in this log, whether Tab Solver runs as the exe or from source (`python -m tabapp`).
- Errors that come from a file or a failure are logged once as `ERROR` with a full traceback
  below it; the request or window call that reported them adds one `INFO` line
  (`request failed: …` / `open_dialog failed: …`) without a second traceback. Simple refusals
  such as "Open a piece first." are only that `INFO` line. Search for `ERROR` and read the traceback from the bottom up: the last line is
  the error, the lines above show where it happened.
- `scan started:`, `scanner exited with code N`, `scan finished:` and `scan of <name> failed`
  mark a scan's life.
- More detail: start with `--debug` (from source: `python -m tabapp --debug`; the exe:
  `TabSolver.exe --debug` from a terminal). Every request to the local server is then logged.

## Developers

### `python -m tabapp` says "No module named tabapp"

- **Cause:** `src` is not on Python's path.
- **Fix:** either `python -m pip install -e ".[app,dev]"` once, or set the path in that
  terminal: Git Bash `PYTHONPATH=src python -m tabapp`; PowerShell `$env:PYTHONPATH = "src"`
  then `python -m tabapp`. Run from the repo root. (`python -m pytest` does not need this.)

### The build fails inside OneDrive

- **Cause:** OneDrive locks and syncs files while PyInstaller writes them ("Access is
  denied", "The process cannot access the file").
- **Fix:** `packaging/build.ps1` already puts PyInstaller's work folder in
  `%LOCALAPPDATA%\TabSolver-build\work`. If deleting or writing `dist\TabSolver` still fails,
  pause OneDrive syncing during the build, or copy the repo outside OneDrive and build there.
  Also close any running `TabSolver.exe` from `dist` first.

### A build self-test fails or times out

`build.ps1` prints the JSON the exe wrote. `"webview": false` means pywebview was not
bundled; a `--window-selftest` error names the failed check (`title`, `bridge_methods`,
`sample_opened`, ...). A self-test that does not finish is killed after 120/180 s. Run the
same flag from source first (`python -m tabapp --window-selftest out.json`).

### Tests hang or leave processes behind

- The scan tests start `tests/app/fake_audiveris.py` as a child Python process; a "slow"
  case sleeps 30 s and must be stopped by the test. If you interrupt pytest (Ctrl+C) during
  those tests, a `python.exe` may linger for up to 30 s; end it in Task Manager if needed.
- `-m realscan` starts the real Audiveris (Java). Interrupting it can leave `java.exe`
  running; end it in Task Manager.
- A test that opens a `Session` or server must close it (`s.close()`, `server.stop()`),
  otherwise threads and temp folders linger and `tmp_path` cannot be deleted on Windows.
- `python -m pytest --durations=15` lists the slowest tests; the full run takes about 50 s.
