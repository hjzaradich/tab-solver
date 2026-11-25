# tab-solver

Reads a MusicXML score and chooses a string and fret for every note on a fretted instrument, so the result is easy to play. It writes the same score back with `<string>` and `<fret>` added, and prints a plain-text tab and a list of problem spots.

## Status

Solver and command line only. The web page and sheet-music scanning are still to come. The library uses the Python standard library only.

## Install

Needs Python 3.10 or newer.

```
pip install .
```

To run from source without installing, from the repo root: `PYTHONPATH=src python -m tabsolver.cli ...` (Git Bash), or in Windows PowerShell `$env:PYTHONPATH = "src"` and then `python -m tabsolver.cli ...`.

## Usage

```
tab-solver tests/fixtures/study.musicxml
```

prints (the fixture is a short study with a chord, a tie, a grace note and a deliberately impossible bar):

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
bar 4, beat 3: close call: B on string 1 fret 7; also string 2 fret 12 (+0.5)
Wrote study.tab.musicxml
```

The tab lists strings top to bottom as string 1, 2, ... (on guitar, high E on top). A `!` under a column marks a moment that cannot be played. The output file defaults to the input name with its suffix replaced by `.tab.musicxml`. The exit code is 0 when a file was written (even with flags) and 2 on an error.

## Options

```
tab-solver INPUT [-o OUTPUT] [--instrument NAME] [--tuning "E2 A2 D3 G3 B3 E4"]
           [--frets N] [--capo N] [--open-reach N] [--barre-reach N]
           [--octave-shift N] [--part N] [--pin ID:STRING:FRET]...
```

- `--instrument` picks a preset (default `guitar`). `--tuning` builds a custom instrument instead, highest string first; the two cannot be combined.
- `--frets`, `--capo`, `--open-reach`, `--barre-reach` override the chosen instrument. Fret numbers in the output are relative to the capo.
- `--octave-shift N` adds N octaves to the written pitches. Without it, a `<transpose>` in the file is used, then a clef octave change, then the instrument's own shift (guitar and bass sound an octave below written).
- `--part N` selects a part, counting from 0.
- `--pin ID:STRING:FRET` forces a note onto a string and fret. `ID` is the note's index among the part's pitched notes in file order, counting from 0. Repeat the option for more pins.

## Measuring the two reach numbers

Both are absolute frets (the capo counts) and describe your hand, not the guitar:

- `--open-reach`: put your index finger on fret 1, without a barre, and stretch your pinky as far as is comfortable. The fret under the pinky is the number (default 5).
- `--barre-reach`: do the same with the index finger flat across all strings, as in a barre chord (default 4).

## Instrument presets

| Name | Tuning (string 6 or lowest first) | Frets | Open reach | Barre reach |
| --- | --- | --- | --- | --- |
| `guitar` | E2 A2 D3 G3 B3 E4 | 19 | 5 | 4 |
| `guitar-drop-d` | D2 A2 D3 G3 B3 E4 | 19 | 5 | 4 |
| `guitar-7` | B1 E2 A2 D3 G3 B3 E4 | 24 | 5 | 4 |
| `bass-4` | E1 A1 D2 G2 | 20 | 4 | 3 |
| `bass-5` | B0 E1 A1 D2 G2 | 20 | 4 | 3 |

## Flags

- `cannot be played`: the notes at that moment cannot be placed. The note stays in the score without tab and nothing is moved or dropped. The reason is one of: outside the instrument's range, only possible on the same string, needs more than four fingers, too far apart for the hand, or a held note would have to be let go.
- `close call`: the chosen spot is only slightly better than another. The message names the alternative and how much worse it scores.

## Licence

To be decided.
