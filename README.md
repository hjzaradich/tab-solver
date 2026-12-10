# Tab Solver

[![Tests](https://github.com/hjzaradich/tab-solver/actions/workflows/tests.yml/badge.svg)](https://github.com/hjzaradich/tab-solver/actions/workflows/tests.yml)

Tab Solver turns sheet music into tab for guitar, bass and other fretted instruments. Open
a MusicXML file (or a scanned PDF or photo of a page) and it chooses a playable string and
fret for every note, the way a player would: few hand jumps, comfortable stretches, held
notes kept down. It shows the result as tab, marks the spots that are hard or impossible,
lets you overrule any note with a click, and saves the tab as MusicXML, text or a project
file.

It runs on Windows, on your own computer only. Nothing is sent over the internet.

![Tab Solver with its sample piece: the sheet music above the tab, the instrument on the left, the problems it found on the right](docs/screenshot.png)

This is a personal project, shared as it is under the [MIT licence](#licence). It works for
its author; no support is promised. What has and has not been checked is listed under
[What has been checked](#what-has-been-checked) and [Known limitations](#known-limitations).

## Starting it

**The built app.** Copy the whole `TabSolver` folder (from `dist\TabSolver\` after a build;
how to build it is in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)) anywhere you like and
double-click `TabSolver.exe`. There is no installer. Keep the
folder together: the exe needs the files next to it. The folder also holds `LICENSE.txt`
and `THIRD-PARTY-NOTICES.txt` (the licences of the software inside the app); pass them on
with it.

The window needs Microsoft Edge WebView2, which Windows 11 already has. If the window cannot
open, Tab Solver opens in your web browser instead (see
[Troubleshooting](docs/TROUBLESHOOTING.md)).

**From source** (Python 3.10 or newer), from this folder:

```
python -m pip install -e ".[app,dev]"
python -m tabapp
```

More in [Running from source](#running-from-source).

## Opening music

Click **Open…** (or drag a file onto the window), or **Try the sample piece**.

| File | What happens |
| --- | --- |
| MusicXML: `.musicxml`, `.xml`, `.mxl` | Read straight away. Export it from MuseScore, Sibelius, Finale, Dorico and others |
| Scan: `.pdf`, `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.bmp` | Read by one of the separate programs homr or Audiveris (see [Scanning](#scanning)) |
| Project: `.tabproj` | Your saved work: the piece, instrument, part and pins |

If the file has several parts (say flute and guitar), a **Part** picker appears in the
Instrument panel. If a file cannot be read, the message says why and the previous piece stays
open.

## Reading the tab

- Each horizontal line is a string. The top line is string 1, the highest-sounding string
  (high E on a guitar). The letters on the left are the strings' notes (with the capo).
- A number is the fret to press, counted from the capo; `0` is the open string. Hover a
  number to see the note name and the finger (1 index … 4 little finger).
- Columns are spaced by time; small numbers are grace notes; bar lines and bar numbers are
  as in the score.
- A note that cannot be placed anywhere is shown above the strings as its name, struck
  through. It stays in the piece without tab. Nothing is ever left out or moved to another
  octave to make things fit.

**Problems** (right-hand panel, and marks in the tab):

| Mark | Meaning |
| --- | --- |
| Red-tinted column with a small triangle | Something there cannot be played as written. The reason: **Out of range** (no string reaches that pitch), **Same string** (two notes only fit on one string), **Too many fingers**, **Too wide** (further apart than your hand reaches) or **Held note released** (a note still ringing has to be let go to play the next one; the new note is placed) |
| Short line under a column | **Close call**: another string/fret is almost as good (its cost is within 0.15 of the chosen one). Worth a look |

Click a problem to jump to it. If most notes are out of range, a hint suggests changing the
**Octave** setting or the instrument.

The status bar shows how many notes were placed, the total "cost" (lower is easier to play)
and how long solving took.

## Showing the sheet music

Switch on **Show sheet music** in the top bar to see a five-line staff above every line of
tab, like a guitar tab book: clef, key and time signatures, the notes with their lengths
(heads, stems, flags, dots), accidentals, rests and ties. Every note sits exactly above its
fret number, and clicking a note on the staff works like clicking its fret number.

The staff is redrawn by Tab Solver from the file **as written** (the spelling, octave and
clef in the MusicXML), whatever the Octave or instrument settings, so it is the place to
check a scan: compare it with the printed page (**Show scan**) and any note the scanner
misread stands out. When the file has no clef, a grey treble clef is assumed (hover it).
Not drawn yet: beams (each note gets its own flag), slurs, articulations, dynamics and
lyrics. The switch is remembered for next time.

## Fixing scanner mistakes

Scans come back with mistakes: a lost clef or key signature, a notehead on the wrong line, a
missed accidental, a smudge read as a note, a missed chord note. You can fix these in Tab
Solver; every fix re-solves the tab. Turn on **Show sheet music** and **Show scan** to see
what you are correcting next to the printed page (fixes also work with the sheet music off).

**Set the key and clef first**, in the **Music** section of the left panel, then fix single
notes:

| Control | What it does |
| --- | --- |
| **Key signature** | One key signature for the whole piece. A note the scanner read as plain F becomes F♯ in a key of one sharp; a note printed with a natural stays natural. If every F, C and G sounds a semitone off after a scan, this is the fix |
| **Clef** | Treble, treble sounding an octave lower (guitar) or bass, for the whole piece. Every note keeps its place on the staff, so its pitch changes. With Octave on Auto, "Treble" and "Treble, sounding an octave lower (guitar)" give the same tab; the choice only changes how the music is drawn. (The page says so under the Clef select.) |
| **Undo** / **Redo** | Step back and forward through your fixes (Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z). Undo also restores the pins as they were before that correction. "3 corrections" counts what can be undone |

Accidentals work as in print: a sharp, flat or natural on a note also applies to later notes on the same line in that bar. So adding a missed sharp fixes the rest of the bar, and deleting or moving a note that carried one changes the later notes back.

Click a note (its fret number or its notehead). Under its alternatives, **Fix this note**:

| Control | What it does |
| --- | --- |
| **▲** / **▼** | Move the note up or down one line or space (keys: ArrowUp / ArrowDown while the note's window is open) |
| **8va ▲** / **8va ▼** | Move it an octave (Shift+ArrowUp / Shift+ArrowDown) |
| **♯ ♭ ♮** / **None** | Set or remove the accidental printed before it; the one it has now is highlighted. Later notes on the same line in that bar follow it, as in print |
| **Add note above** / **Add note below** | Add a chord note a third above or below, with the same length |
| **Delete note** | Remove the note (key: Delete). A lone note becomes a rest of the same length, so nothing else moves |

After a move or an accidental change the window stays on the note; after adding, it moves to
the new note. Pins follow their notes; a pin that no longer fits is removed with a message.
Fixes do not change rhythm or bar lines: for those, use a notation program such as MuseScore.
A project saved after fixing (**Export → Project file**) contains the fixed music, not the
list of fixes; opening any file clears the undo history.

### Rhythm, missing notes and bar lines: MuseScore

For what these tools cannot fix (a wrong rhythm, a note where the scanner saw nothing, a
missing bar line), Tab Solver hands the piece to the free notation program
[MuseScore Studio](https://musescore.org/download) and takes it back. Install MuseScore once;
Tab Solver finds it by itself.

1. In the **Music** section click **Edit in MuseScore…**. After a few seconds MuseScore opens
   on the piece ("Tab Solver edit").
2. Make your changes in MuseScore and press **Ctrl+S** there (it saves in place, no
   questions). Tab Solver's banner then says "Saved changes are waiting."
3. Click **Load changes** in Tab Solver. The tab is solved again; pins are cleared, because
   the notes may have changed.

You can go back and forth as often as you like; click **Done** when finished (it says
**Done without loading** while a save is waiting, and Tab Solver tells you the changes were
not loaded). While MuseScore has the piece, the fixes in Tab Solver (clef, key, Fix this
note, Undo, Redo) are paused, so nothing you change here is lost by the next load; after
**Done**, **Undo** brings back the music from before. Tab Solver never closes MuseScore: close
it yourself, before you close Tab Solver.

## Changing a note (pins)

Click a fret number. A small window lists every place that note can be played, each with
how much harder the whole piece would become ("+0.5"; "same" when it makes no real
difference). Click one to **pin** the note there: the rest of the piece is worked out again
around it. Pinned notes have a small dot.

To undo, click the note and choose **Unpin**, or **Clear all pins** in the Instrument panel.
A pinned note's list shows only its pin; unpin it to see the other places again.

Changing the instrument, capo, reach or octave keeps the pins that still make sense and
removes the others with a message. Changing the part removes all pins.

## Instrument, capo and reach

The **Instrument** panel (left):

| Setting | Meaning |
| --- | --- |
| Instrument | Guitar; Guitar, drop D; 7-string guitar; Bass, 4 strings; Bass, 5 strings; or Custom tuning |
| Tuning | For Custom tuning: note names from the lowest string to the highest, e.g. `D2 A2 D3 G3 A3 D4` |
| Frets | Highest fret on your neck |
| Capo | Capo fret (0 = none). Tab numbers are then counted from the capo |
| Reach, open hand / Reach, with barre | How far your hand stretches (below) |
| Octave | Auto, or move the written notes up or down (up to 3 octaves). Guitar and bass music is written an octave above where it sounds; Auto handles that, for Custom tuning too. Use this if everything comes out too high or out of range |
| Part | Which part of the file to show (only when there are several) |

Every change is applied at once and remembered for next time.

**Measuring your two reach numbers** (they describe your hand, not the instrument):

1. Put your index finger on fret 1, normally (no barre). Stretch your little finger along
   the same string as far as is comfortable. The fret under it is **Reach, open hand**
   (default 5 on guitar, 4 on bass).
2. Do the same with the index finger flat across all strings, as in an F barre chord. That
   fret is **Reach, with barre** (default 4 on guitar, 3 on bass).

Higher numbers allow wider stretches. Frets get narrower up the neck, so the same hand
reaches further in frets there; Tab Solver accounts for that.

**Custom tuning and Octave:** a custom tuning is read like a guitar: Auto assumes the music
is written an octave above where it sounds, as guitar and bass music is. If your instrument's
music is written at the pitch it sounds (for example a ukulele or mandolin part), set
**Octave** to "As written".

## Scanning

Scans are read by one of two free programs that you install separately (they are large and
have their own licences, so they are not included). One is enough; with both, each reads
what it reads best.

| Program | Reads best | Size | How to get it |
| --- | --- | --- | --- |
| **homr** | Photos of sheet music, also bent or tilted pages | about 450 MB | Three commands, below |
| **Audiveris** | PDFs and clean, flat scans | about 200 MB | A Windows installer |

On the one phone photo both were tried on (16 bars, 110 notes), homr put 109 notes in the
right place and Audiveris 87.

**Installing homr.** It is a Python package, so it needs Python 3.11 or newer
(<https://www.python.org/downloads/>). In PowerShell:

```
py -m venv "$env:LOCALAPPDATA\Programs\homr"
& "$env:LOCALAPPDATA\Programs\homr\Scripts\python.exe" -m pip install "homr[cpu]==0.7.1"
& "$env:LOCALAPPDATA\Programs\homr\Scripts\homr.exe" --init
```

The second command downloads about 125 MB and the third homr's model files, about 150 MB
more. 0.7.1 is the version Tab Solver was tested with. To remove homr, delete the folder
`%LOCALAPPDATA%\Programs\homr`.

**Installing Audiveris.** Download the Windows installer from
<https://github.com/Audiveris/audiveris/releases/latest> and install it with the default
settings.

**Scanning.**

1. Open a PDF or picture in Tab Solver. A banner shows progress ("Finding the staves…",
   "Reading row 2…"). A one-row page takes about 10 seconds with homr and 15 with
   Audiveris; a phone photo of three rows took about 40 seconds with homr.
2. When it finishes, the tab appears. **Show scan** puts the original page next to it.

**Which program reads a file.** The **Scanner…** dialog, at the bottom of the Instrument
panel, shows whether each program was found and has the setting **Read pages with**:

- **Automatic** (the default): homr reads pictures and Audiveris reads PDFs. If that
  program is not installed, the other one reads the file. If it fails, the other one tries,
  and a notice says so.
- **Always homr** / **Always Audiveris**: only that program is ever tried.

Tab Solver finds both programs in their usual folders. If one is somewhere else, open
**Scanner…** → **Choose location…** next to it and pick `homr.exe` or `Audiveris.exe` (only
in the app window; in a browser, set the environment variable `HOMR_EXE` or `AUDIVERIS_EXE`
to its full path).

**Bars that do not add up.** In a scanned piece Tab Solver adds up every bar. A bar whose
notes and rests do not fill it (3 beats in 4/4, say) gets **≠** after its number above the
tab, and the Problems panel names those bars: a note or a rest was probably missed or
misread there, so compare them with **Show scan** first. Where a voice merely stops early
while the other voice rests, probably only a rest was not read and the tab is right; such
bars are named but not marked (a note missing at the very end of that voice would look the
same, so glance at them too). The check cannot see a wrong pitch or a note missing from
inside a chord, and it leaves alone pickup bars and bars split in two by a repeat sign.

Scanners make mistakes. Wrong pitches, the key and the clef are fixed in Tab Solver (see
[Fixing scanner mistakes](#fixing-scanner-mistakes)); rhythm and bar lines through
**Edit in MuseScore…**. Clean, straight, printed pages scan best; handwriting does not work.

A phone photo works only when the page is flat, straight-on and fills the picture; a
flatbed or phone scanning app at 300 dpi is much better. After a scan Tab Solver says when
the picture was too small, when clefs could not be read, or when pages without music were
skipped (see [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)). A page that bends, as in a
photo of an open book, is read a second time with looser settings ("Second try, for a curved
page."), which takes about twice as long.

## Saving your work

**Export ▾** in the top bar:

| Choice | File | Use |
| --- | --- | --- |
| MusicXML | `<name>.tab.musicxml` | The score with a tab staff added below it, written the way MuseScore reads tab; not yet checked in MuseScore itself |
| Text | `<name>.tab.txt` | Plain-text tab plus the list of problems, for printing or pasting |
| Project | `<name>.tabproj` | Everything (piece, instrument, part, pins) to continue later; open it with **Open…** |

In the app window you choose where to save; in a browser the file goes to Downloads.

## Where settings and logs live

| What | Where |
| --- | --- |
| Settings (last instrument, scanner and MuseScore locations, which scanner reads pages, Show sheet music) | `%APPDATA%\TabSolver\settings.json` |
| Log (every error, with details) | `%APPDATA%\TabSolver\logs\app.log` (plus up to 3 older ones, `app.log.1`…) |
| Temporary copies of open files | a `tabsolver-…` folder in `%TEMP%`, removed when the app closes |

Type `%APPDATA%\TabSolver` into the File Explorer address bar to get there. Deleting
`settings.json` resets the settings. If the settings file is damaged it is renamed
`settings.json.bad` and defaults are used.

## Running from source

Python 3.10 or newer. Either install once:

```
python -m pip install -e ".[app,dev]"
```

or skip installing and set the path in each terminal: Git Bash `PYTHONPATH=src python -m tabapp`,
PowerShell `$env:PYTHONPATH = "src"` and then `python -m tabapp`.

```
python -m tabapp
python -m tabapp tests/fixtures/study.musicxml
python -m tabapp --browser
python -m pytest
```

All start-up options, building `TabSolver.exe` and how to change the code are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## The `tab-solver` command line

The solver also works without the app: it reads a MusicXML file, prints text tab and the
problems, and writes the score back with a tab staff added below it. Real run on the sample
piece:

```
PYTHONPATH=src python -m tabsolver.cli tests/fixtures/study.musicxml -o "$TEMP/study.tab.musicxml"
```

```
guitar: E2 A2 D3 G3 B3 E4
E|0--3--5--3--|0-----|---0--|---7--|
B|------------|1--1--|3-----|------|
G|------------|0-----|------|------|
D|------------|2-----|------|------|
A|------------|3-----|------|------|
E|1-----------|------|------|1-----|
                                !

bar 4, beat 3: cannot be played: F would have to be let go to play B
Wrote C:\Users\<you>\AppData\Local\Temp\study.tab.musicxml
```

(The user name in the last line is shortened; everything else is exactly as printed.)

A `!` marks a column with a "cannot be played" flag (here the held low F has to be let go;
the B itself is placed). Exit code 0 when a file was written (even with problems), 2 on an
error. After `pip install -e .` the same command is `tab-solver`:

```
tab-solver INPUT [-o OUTPUT] [--instrument NAME] [--tuning "E2 A2 D3 G3 B3 E4"]
           [--frets N] [--capo N] [--open-reach N] [--barre-reach N]
           [--octave-shift N] [--part N] [--pin ID:STRING:FRET]...
```

| Option | Meaning |
| --- | --- |
| `-o` | Output file (default: input name with `.tab.musicxml`) |
| `--instrument` | Preset (default `guitar`): `guitar`, `guitar-drop-d`, `guitar-7`, `bass-4`, `bass-5` |
| `--tuning` | Custom tuning, lowest string first (lower-case names like `e2` are fine); read like a guitar, an octave above where it sounds (add `--octave-shift 0` for music written at pitch); cannot be combined with `--instrument` |
| `--frets`, `--capo`, `--open-reach`, `--barre-reach` | Override the instrument |
| `--octave-shift` | Octaves added to written notes (otherwise: the file's transposition, then a clef octave mark, then the instrument's default) |
| `--part` | Part number, counting from 0 |
| `--pin` | `ID:STRING:FRET` forces a note; ID is the note's position among the part's notes (rests excluded), from 0; tied notes keep the first note's id. Repeatable |

Presets:

| Name | Tuning (lowest string first) | Frets | Reach, open hand | Reach, barre |
| --- | --- | --- | --- | --- |
| `guitar` | E2 A2 D3 G3 B3 E4 | 19 | 5 | 4 |
| `guitar-drop-d` | D2 A2 D3 G3 B3 E4 | 19 | 5 | 4 |
| `guitar-7` | B1 E2 A2 D3 G3 B3 E4 | 24 | 5 | 4 |
| `bass-4` | E1 A1 D2 G2 | 20 | 4 | 3 |
| `bass-5` | B0 E1 A1 D2 G2 | 20 | 4 | 3 |

## What has been checked

| Check | Result |
| --- | --- |
| Automated tests (`python -m pytest`) | 1775 passed, 2 skipped, 4 opt-in tests deselected (2026-12-10; about 2 minutes). On GitHub the suite passed on Windows with Python 3.10 and 3.12 on its first run (2026-11-28) |
| Real MuseScore Studio 4.7.7 round trip (`python -m pytest -m realmusescore`) | Passed: the study to `.mscz` and back keeps all 15 pitches (about 14 s; no window opened) |
| The exported tab staff in MuseScore, Guitar Pro, TuxGuitar | **Not yet checked.** To check MuseScore: install MuseScore Studio 4, run `python -m pytest -m realmusescore`, then open an exported `.tab.musicxml` in MuseScore and look for a tab staff under the notes with the same fret numbers Tab Solver shows. Guitar Pro and TuxGuitar: not checked |
| **Edit in MuseScore**, in a browser with the real MuseScore | Sample: "Opening the piece in MuseScore…", then MuseScore's window opened on it; a save simulated by converting a changed copy over the hand-off file showed "Saved changes are waiting."; **Load changes** changed the first note (E4 fret 0 to F4 fret 1) and cleared the pin with its notice; Ctrl+Z brought the old music and the pin back; **Done** hid the banner. After the review fixes: the banner appears at once, corrections are disabled with the reason (ArrowUp does nothing) while MuseScore has the piece and after a load until **Done**; **Done without loading** gives "Changes saved in MuseScore were not loaded." |
| Real scan with Audiveris 5.11.0 (`python -m pytest -m realscan`) | Passed on one synthetic printed staff (8 notes read correctly; about 26 s) |
| Real scan with homr 0.7.1 (`python -m pytest -m realhomr`) | Passed on the same staff (8 notes read correctly). On the owner's phone photo: 109 of 110 notes in the right place, key signature right, 37 s (2026-11-27) |
| Fixing scanner mistakes, by hand in a browser | Sample: key of 3 sharps drawn and the Cs and Gs re-fretted, undone; a note moved up twice by keyboard with the popover following it; ♯, ♮, None; add above, delete; Ctrl+Z back to the start; light and dark, 900 px. Real scan of the test page: a note moved up and back; treble-8 clef (tab unchanged on Octave Auto, an octave lower on "As written") |
| **Show sheet music**, by hand in a browser | Sample and the scanned test page drawn correctly in light and dark mode at 1400 and 900 px; notehead click opens the popover; the tab with the switch off is unchanged |
| Window self-test from source (`--window-selftest`) | Passed: window opens, page and bridge work, sample drawn |
| Built `TabSolver.exe`: `--selftest` and `--window-selftest` | Both passed (exe 4.5 MB, folder 23.1 MB; rebuilt after the final fix wave) |
| The page, walked through by hand in a browser | Done (sample, pins, capo, bass, export, narrow window, dark mode) |

**Not yet tried by hand:** clicking the native Open, Save and "Choose location…" dialogs in
the real window (only simulated in tests); editing in MuseScore's own window and pressing
Ctrl+S there (the save was simulated). One phone photo of a printed page was tried on
2026-11-25: it now opens, but with wrong notes, because the photo was small and the page
curved. Expect rough edges there, and see
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) if something goes wrong.

## Known limitations

- The weights that decide what is "easy to play" are tuned on a small reference set (8 pieces,
  187 notes), not on many players.
- The tab staff in the MusicXML export is not yet checked in MuseScore, Guitar Pro or TuxGuitar.
- A file whose tab staff is above the notes, or is not a plain copy of them, is not folded in:
  such a file still shows its notes twice.
- A piece with a bar whose time unit changes in the middle cannot be exported as MusicXML
  (the text and project exports work).
- TIFF scans (`.tif`, `.tiff`) are read, but the window cannot show the original page next
  to the tab.
- `TabSolver.exe` is not code-signed, so Windows SmartScreen may warn on the first start
  ("More info" → "Run anyway").
- Only barres with the index finger are considered.
- Scanner mistakes in pitch (key, clef, single notes) are fixed in Tab Solver; mistakes in
  rhythm or bar lines need MuseScore (**Edit in MuseScore…**).

## More documentation

| Document | For |
| --- | --- |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Something does not work |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Setup, tests, building, how to change things |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the code fits together |
| [docs/SOLVER.md](docs/SOLVER.md) | How strings and frets are chosen |
| [docs/API.md](docs/API.md) | The page ↔ Python interface and the project file format |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Why things are the way they are |
| [docs/OPEN-ITEMS.md](docs/OPEN-ITEMS.md) | Known issues and the to-do list |

## Licence

Tab Solver is under the [MIT licence](LICENSE): you may use, change and pass it on, also
commercially, as long as the copyright notice stays with it. It comes without any warranty.

The built app contains Python, pywebview and a few other packages by others, each under
its own licence; the build writes them all into `THIRD-PARTY-NOTICES.txt` next to
`TabSolver.exe`. The programs Tab Solver can start but does not contain (homr, Audiveris,
MuseScore Studio) have their own licences; you install them yourself.
