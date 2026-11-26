# API reference

The page talks to Python through two doors into the same `Session` object
(`src/tabapp/session.py`):

- the **HTTP API** served by `src/tabapp/server.py` (used in the window and in a browser);
- the **bridge** in `src/tabapp/desktop.py` (only in the native window; it is the only
  door that handles file paths).

Almost every call answers with the **view**: one JSON object describing everything on
screen. The page throws the old view away and redraws from the new one.

Contents: [Access rules](#access-rules) · [Routes](#routes) · [The view](#the-view) ·
[Bridge methods](#bridge-methods) · [Project file format](#project-file-format)

---

## Access rules

Checked in `_Handler._check_access` before any route runs.

| Rule | Failing it gives |
| --- | --- |
| The server listens on `127.0.0.1` only, on a free port (or `--port N`). | — |
| Every `/api/` request carries the per-run token in the header `X-App-Token`. Only `GET /api/export` and `GET /api/original` may carry it as `?token=` instead (they are fetched by a link, which cannot set a header). | `403 {"error": "Forbidden"}` |
| The `Host` header is `127.0.0.1:<port>` or `localhost:<port>` (also checked for `/` and every static name that ends in `.html` once percent-decoded and lower-cased, e.g. `/index%2Ehtml`, `/INDEX.HTML`, since the page contains the token). | `403 {"error": "Forbidden"}` |
| POST bodies: a missing `Content-Length` means an empty body (unless a `Transfer-Encoding` header is sent: chunked bodies are not supported). A `Content-Length` that is not a plain number, or a body shorter than it says (the client hung up), is rejected and nothing is acted on. JSON bodies are at most 1 MB (`MAX_JSON_BYTES`), uploads at most 100 MB (`MAX_UPLOAD_BYTES`). | `400 Bad request.` (malformed, short, chunked, JSON over 1 MB) / `413 That file is too large.` (upload over 100 MB) |

The token is a fresh `secrets.token_urlsafe(24)` per run. The server writes it into
`index.html` in place of `{{TOKEN}}` (`<meta name="app-token">`); `web/api.js` reads it
from there.

Every reply has `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`; HTML
replies also carry a Content-Security-Policy that allows only the page's own files.

**Errors.** Every error reply is JSON `{"error": "<text>"}`:

| Status | When | Text |
| --- | --- | --- |
| 400 | A `SessionError` (the command was refused; the text is for the player). Logged as one `INFO` line `request failed: <text>`; a wrapped error was already logged by the session with its traceback | e.g. `Open a piece first.` |
| 400 | Malformed body, missing JSON key | `Bad request.` |
| 403 | Token or Host wrong | `Forbidden` |
| 404 | Unknown path, or no scanned page to show | `Not found.` |
| 405 | Known path, wrong method | `Method not allowed.` |
| 413 | Upload over 100 MB | `That file is too large.` |
| 500 | A bug (logged with traceback) | `Something went wrong. Details are in the log.` |

A failed command changes nothing: the session keeps its previous state.

---

## Routes

The route table is `ROUTES` in `src/tabapp/server.py`: `(method, path) -> handler name`.
Static files (`/`, `/index.html`, `/style.css`, `/app.js`, ...) are served from
`src/tabapp/web/` and are not in the table.

Examples assume `$T` is the token and the server is on port 8765.

### GET /api/state

The whole view. Pending notices are returned once and then cleared.

```
GET /api/state
X-App-Token: $T

200 {"app": {"version": "0.1.0"}, "document": null, "instrument": {...}, "presets": [...],
     "score": null, "pins": {}, "notices": [], "scan": {"state": "idle", "message": "", "file": ""},
     "scanner": {...}}
```

### GET /api/scan

The scan state alone, for polling once a second while a scan runs. Never consumes notices.

```
GET /api/scan
X-App-Token: $T

200 {"state": "running", "message": "Reading the notes…", "file": "page.pdf"}
```

### POST /api/open

Opens uploaded file bytes. The body is the raw file (`application/octet-stream`); the
name travels only as `?name=` and is used as a label and for its suffix, never as a path.
A scan file (`.pdf`, `.png`, ...) starts a scan and returns at once with
`scan.state == "running"`. Scan refusals: `A scan is already running.`; `Scanning needs the
free program Audiveris, which was not found on this computer. Install it, then try again.
(Scanner… shows where Tab Solver looks.)`; `The scanner could not be started: <reason>` (the
state stays `idle`); `Tab Solver is closing.` (after the session was closed).

```
POST /api/open?name=Etude%201.musicxml
X-App-Token: $T
Content-Type: application/octet-stream

<file bytes>

200 <view>
400 {"error": "Cannot open notes.txt: this file type is not supported."}
```

### POST /api/open-sample

Opens the bundled sample (`src/tabapp/samples/study.musicxml`), shown as
"Sample study.musicxml". Body: `{}` or empty.

```
POST /api/open-sample
200 <view>
```

### POST /api/instrument

Changes instrument fields and/or the part. Any subset of `preset`, `tuning`, `frets`,
`capo`, `open_reach`, `barre_reach`, `octave_shift`, `part`; missing fields keep their
value, unknown keys are ignored. Re-reads and re-solves the open piece, drops pins that no
longer fit (all pins when the part changes, with a notice), and saves the instrument to
`settings.json`.

- `preset`: a preset id, or `null` for a custom tuning. Choosing a new preset also brings
  its frets and reach numbers unless the same request sets them. Choosing `null` without
  `tuning` starts from the tuning on screen.
- `tuning`: pitch names, highest-numbered (lowest) string first, e.g. `"D2 A2 D3 G3 B3 E4"`
  (lower-case letters such as `"d2"` are accepted); 1 to 12 strings. Only used when
  `preset` is `null`. A custom tuning is read like a guitar: with `octave_shift` `null` the
  music is taken as written an octave above where it sounds; `0` reads it as written.
- `frets` 1–36; `capo` 0 to `frets` − 1; `open_reach` and `barre_reach` 2–12 (whole numbers;
  `true`/`false` are refused).
- `octave_shift`: `null` (auto) or a whole number from -3 to 3.

The refusal messages (each a 400; nothing changes):

| Problem | Message |
| --- | --- |
| `frets` | `Frets must be a whole number from 1 to 36.` |
| `capo` | `Capo must be a whole number from 0 to <frets − 1>.` (e.g. `… from 0 to 18.`) |
| `open_reach` / `barre_reach` | `Reach, open hand must be a whole number from 2 to 12.` / `Reach, with barre must be …` |
| `octave_shift` | `Octave must be a whole number from -3 to 3.` |
| a tuning word | `"<word>" is not a note name. Write the tuning low string first, like E2 A2 D3 G3 B3 E4.` |
| empty tuning | `The tuning needs at least one string.` |
| more than 12 strings | `A tuning can have at most 12 strings.` |
| `preset` | `Unknown instrument: <id>` |
- `part`: 0-based index into `document.parts`.

```
POST /api/instrument
{"capo": 2}
200 <view>        (score.string_labels is now ["F#", "C#", "A", "E", "B", "F#"])

POST /api/instrument
{"capo": 30}
400 {"error": "Capo must be a whole number from 0 to 18."}

POST /api/instrument
{"part": 3}
400 {"error": "This file has no part 3."}
```

### POST /api/pin

Forces one note onto a string and fret (fret relative to the capo) and re-solves.
All three values must be JSON integers.

```
POST /api/pin
{"note_id": 0, "string": 2, "fret": 5}
200 <view>        (pins == {"0": [2, 5]}, that note has "pinned": true)

POST /api/pin
{"note_id": 0, "string": 3, "fret": 5}
400 {"error": "That note cannot be played on string 3, fret 5."}

POST /api/pin
{"note_id": 0}
400 {"error": "Bad request."}
```

### POST /api/unpin

Lets the solver choose for that note again. Unpinning a note that is not pinned is a no-op.

```
POST /api/unpin
{"note_id": 0}
200 <view>
```

### POST /api/clear-pins

Removes every pin and re-solves. Body: `{}` or empty.

```
POST /api/clear-pins
200 <view>
```

### GET /api/export

Downloads the open piece. `format` is one of `EXPORT_FORMATS` in `src/tabapp/session.py`:

| `format` | File name | Content-Type |
| --- | --- | --- |
| `musicxml` | `<stem>.tab.musicxml` | `application/vnd.recordare.musicxml+xml` |
| `text` | `<stem>.tab.txt` | `text/plain; charset=utf-8` |
| `project` | `<stem>.tabproj` | `application/octet-stream` |

`<stem>` is the document name without its last suffix.

```
GET /api/export?format=text&token=$T

200 Content-Type: text/plain; charset=utf-8
    Content-Disposition: attachment; filename*=UTF-8''Sample%20study.tab.txt
    <file bytes>

GET /api/export?format=pdf&token=$T
400 {"error": "Unknown export format: pdf"}
```

### GET /api/original

The scanned page the open piece came from (PDF or image), served inline so the page can
show it next to the tab. 404 when the open piece was not scanned. The page adds
`&rev=<document.revision>` so a new scan never shows a cached older picture; the server
ignores that parameter. For `document.original_kind == "unsupported"` (TIFF) the page does
not request it and shows `This image type cannot be previewed here.` instead.

```
GET /api/original?token=$T
200 Content-Type: application/pdf
404 {"error": "Not found."}
```

There is deliberately **no** route to set the scanner location: a route that stores the
path of a program the app later runs would be the riskiest thing the server could expose.
See `Bridge.choose_scanner` below and [DECISIONS.md](DECISIONS.md).

---

## The view

Built by `Session.view()` (`src/tabapp/session.py`); the `score` part by
`build_score_view` (`src/tabapp/viewmodel.py`). Every key below comes from a real run
(`Session().view()` before and after `open_sample()`); `tests/test_docs.py` fails if a key
is added to the view without being listed here.

Notation: `a.b` is key `b` inside object `a`; `a[].b` is key `b` of each item of list `a`.

### Top level

| Key | Type | Meaning |
| --- | --- | --- |
| `app` | object | |
| `app.version` | string | `tabapp.__version__`, e.g. `"0.1.0"` |
| `document` | object or null | The open piece; `null` before anything is opened |
| `instrument` | object | The instrument in use (always present) |
| `presets` | list | The built-in instruments for the picker |
| `score` | object or null | The solved piece; `null` when nothing is open |
| `pins` | object | Note id (as a string) → `[string, fret]`, e.g. `{"0": [2, 5]}` |
| `notices` | list of strings | One-time messages (e.g. `Removed 1 pin that no longer fits.`; after a scan: several movements, skipped pages, a small picture, staves without a clef). Returned once, then cleared |
| `scan` | object | State of the background scan |
| `scanner` | object | Where Audiveris is |

### document

| Key | Type | Meaning |
| --- | --- | --- |
| `document.name` | string | Display name (file name, or `Sample study.musicxml`). Never used as a path |
| `document.kind` | string | `"musicxml"`, `"project"` or `"scan"` |
| `document.parts` | list of strings | One name per part (`<part-name>`, or `Part N` when blank) |
| `document.part` | int | Index of the part shown (0-based) |
| `document.has_original` | bool | True when the piece came from a scan, so `GET /api/original` works |
| `document.original_kind` | string or null | `"pdf"` (shown in a frame), `"image"` (shown as a picture), `"unsupported"` (a `.tif`/`.tiff` page, which the window cannot draw: the panel says `This image type cannot be previewed here.`), or `null` without a scan |
| `document.revision` | int | Counts the documents loaded in this run (any kind: file, project, sample or scan); rises by one with each, never on other commands. The page keys its cached scan preview on it, so two scans with the same file name never share a picture |

### instrument

The `InstrumentConfig` fields (`src/tabapp/instrument_config.py`) plus three derived ones.

| Key | Type | Meaning |
| --- | --- | --- |
| `instrument.preset` | string or null | Preset id, or `null` for a custom tuning |
| `instrument.tuning` | string | The custom tuning text (meaningful only when `preset` is `null`) |
| `instrument.frets` | int | Highest fret on the neck |
| `instrument.capo` | int | Capo fret (0 = none) |
| `instrument.open_reach` | int | Highest fret the little finger reaches with the index on fret 1, no barre |
| `instrument.barre_reach` | int | The same with a barre |
| `instrument.octave_shift` | int or null | `null` = auto; else octaves added to written pitches |
| `instrument.name` | string | Solver instrument name (`"guitar"`, `"custom"`, ...) |
| `instrument.tuning_text` | string | The tuning in effect, lowest string first, e.g. `"E2 A2 D3 G3 B3 E4"` |
| `instrument.string_count` | int | Number of strings |

### presets[]

From `preset_list()` in `src/tabapp/instrument_config.py`, in `PRESETS` order.

| Key | Meaning |
| --- | --- |
| `presets[].id` | Key in `tabsolver.instrument.PRESETS` (`"guitar"`, `"guitar-drop-d"`, `"guitar-7"`, `"bass-4"`, `"bass-5"`) |
| `presets[].name` | Solver name (same as the id today) |
| `presets[].label` | What the picker shows (`PRESET_LABELS`), e.g. `"Guitar, drop D"` |
| `presets[].tuning` | Tuning, lowest string first |
| `presets[].frets` | Highest fret |
| `presets[].open_reach` | Default open reach |
| `presets[].barre_reach` | Default barre reach |

### score

| Key | Type | Meaning |
| --- | --- | --- |
| `score.string_labels` | list of strings | Letter of each string, string 1 first (high E on a guitar). Includes the capo: capo 2 turns `E` into `F#` |
| `score.moments` | list | One entry per moment (a point in time where notes start), in time order |
| `score.flags` | list | Problems, in piece order (within one moment, "cannot be played" before close calls) |
| `score.stats` | object | Counts for the status bar and the Problems panel |
| `score.hints` | list of strings | Advice for the whole piece. Today only `RANGE_HINT` ("Most notes are outside this instrument's range...") when more than half the notes are flagged out of range |

#### score.moments[]

| Key | Type | Meaning |
| --- | --- | --- |
| `score.moments[].index` | int | Position in the list (referenced by `score.flags[].moment`) |
| `score.moments[].measure` | string | MusicXML measure number of the moment's first note |
| `score.moments[].beat` | string | Beat in the measure, 1-based: `"3"`, `"2.5"`, `"1.333"` (`format_beat`) |
| `score.moments[].onset` | float | Quarter notes from the start of the piece |
| `score.moments[].flag` | string or null | `"unplayable"` beats `"close_call"` beats `null`; colours the column |
| `score.moments[].flag_titles` | list of strings | Distinct titles of this moment's flags, so the column can be described in words |
| `score.moments[].notes` | list | The notes that **start** here, by id |

#### score.moments[].notes[]

| Key | Type | Meaning |
| --- | --- | --- |
| `score.moments[].notes[].id` | int | Note id: index among the part's pitched notes in file order (tied notes keep the first id). Used by pins |
| `score.moments[].notes[].name` | string | Sounding pitch, sharps only, e.g. `"F#3"` |
| `score.moments[].notes[].duration` | float | Quarter notes (0 for a grace note) |
| `score.moments[].notes[].grace` | bool | Grace note (drawn smaller) |
| `score.moments[].notes[].placed` | bool | False when the note could not be placed (drawn struck through above the strings) |
| `score.moments[].notes[].string` | int or null | String number, 1 = highest |
| `score.moments[].notes[].fret` | int or null | Fret relative to the capo |
| `score.moments[].notes[].finger` | int or null | 0 open, 1 index ... 4 little finger |
| `score.moments[].notes[].pinned` | bool | The player pinned this note |
| `score.moments[].notes[].alternatives` | list | Every spot the note could take; empty for unplaced notes. A pinned note lists only its pin |

#### score.moments[].notes[].alternatives[]

The chosen spot comes first, then the rest by extra cost.

| Key | Type | Meaning |
| --- | --- | --- |
| `score.moments[].notes[].alternatives[].string` | int | String |
| `score.moments[].notes[].alternatives[].fret` | int | Fret (relative to the capo) |
| `score.moments[].notes[].alternatives[].extra` | float | How much more the whole solution would cost, rounded to 2 places (0 for the chosen spot) |
| `score.moments[].notes[].alternatives[].current` | bool | True for the spot in use |

#### score.flags[]

| Key | Type | Meaning |
| --- | --- | --- |
| `score.flags[].kind` | string | `"unplayable"` or `"close_call"` |
| `score.flags[].reason` | string | `out_of_range`, `same_string`, `too_many_fingers`, `too_wide`, `held_note` or `close_call` |
| `score.flags[].title` | string | Short label from `FLAG_TITLES` (`"Out of range"`, `"Held note released"`, `"Close call"`, ...) |
| `score.flags[].measure` | string | Measure of the flagged moment |
| `score.flags[].beat` | string | Beat, formatted like `moments[].beat` |
| `score.flags[].note_ids` | list of int | Notes starting at the flagged moment (a close call names its one note) |
| `score.flags[].message` | string | Sentence from the solver, e.g. `"F would have to be let go to play B"` |
| `score.flags[].moment` | int | Index into `score.moments` (for "show me") |

A `held_note` flag has kind `"unplayable"` but its new notes **are** placed: the held note
is what gives way. That is why `stats` counts `unplaced` and `released` separately.

#### score.stats

| Key | Meaning |
| --- | --- |
| `score.stats.notes` | Notes in the part |
| `score.stats.placed` | Notes with a string and fret |
| `score.stats.unplaced` | `notes - placed` |
| `score.stats.released` | Number of `held_note` flags |
| `score.stats.unplayable` | Number of flags of kind `"unplayable"` (includes `held_note`) |
| `score.stats.close_calls` | Number of close-call flags |
| `score.stats.cost` | Total cost of the solution, rounded to 2 places |
| `score.stats.solve_ms` | How long the last solve took, in whole milliseconds |

### scan

| Key | Meaning |
| --- | --- |
| `scan.state` | `"idle"`, `"running"` or `"error"` |
| `scan.message` | Progress text while running (`progress_message` in `src/tabapp/scan.py`); the error text on error. An error's first line is the sentence for the player; further lines are an optional second sentence (no staff lines found) and up to 8 of the scanner's last output lines, without stack traces |
| `scan.file` | Display name of the file being scanned |

### scanner

| Key | Meaning |
| --- | --- |
| `scanner.path` | The location the player chose, or `""` for automatic |
| `scanner.found` | True when `find_audiveris` finds the program now |
| `scanner.download_url` | `AUDIVERIS_URL`, the Audiveris releases page |

### Example: the sample piece, one moment

Real output (`Session().open_sample()`, moment 9 of 10):

```json
{
  "index": 9, "measure": "4", "beat": "3", "onset": 14.0,
  "flag": "unplayable", "flag_titles": ["Held note released", "Close call"],
  "notes": [{
    "id": 14, "name": "B4", "duration": 2.0, "grace": false, "placed": true,
    "string": 1, "fret": 7, "finger": 4, "pinned": false,
    "alternatives": [
      {"string": 1, "fret": 7, "extra": 0.0, "current": true},
      {"string": 2, "fret": 12, "extra": 0.5, "current": false},
      {"string": 3, "fret": 16, "extra": 0.9, "current": false}
    ]
  }]
}
```

and its `stats`: `{"notes": 15, "placed": 15, "unplaced": 0, "released": 1, "unplayable": 1,
"close_calls": 1, "cost": 5.79, "solve_ms": 3}`.

---

## Bridge methods

`Bridge` in `src/tabapp/desktop.py`. pywebview exposes each public method to the page as
`window.pywebview.api.<name>(...)`, returning a Promise; `web/api.js` `bridge()` returns that
object, or `null` in a plain browser. The bridge appears a moment after the page loads
(the window fires `pywebviewready`), so the page asks for it at each use.

No bridge method ever throws into JavaScript (`_contained`): a `SessionError` becomes
`{"error": "<its text>"}` (logged as one `INFO` line `<method> failed: <text>`, no second
traceback); anything else is logged and becomes
`{"error": "Something went wrong. Details are in the log."}`.

| Method | Does | Returns |
| --- | --- | --- |
| `open_dialog()` | Native Open dialog (music, scans, projects, or all files), then `Session.open_path` | the view; `null` when cancelled; `{"error"}` |
| `save_dialog(fmt)` | Asks `Session.export(fmt)` for the suggested name first (so "Open a piece first." comes before any dialog), shows a Save dialog, then `Session.export_to(fmt, path)` | `{"saved": "<full path>"}`, `{"cancelled": true}`, or `{"error"}` |
| `choose_scanner()` | Native Open dialog for `*.exe`, then `Session.set_audiveris_path` (saved in settings) | the view; `null` when cancelled; `{"error"}` |
| `open_external(url)` | Opens `url` in the web browser, but only if it equals `AUDIVERIS_URL` | `true`/`false` |

In browser mode there is no bridge: Open uses a file input and `POST /api/open`, Export
uses a download link to `GET /api/export`, and the scanner dialog says to use the desktop
app (or the `AUDIVERIS_EXE` environment variable) to change the scanner location.

---

## Project file format

A `.tabproj` file (`src/tabapp/project.py`) is UTF-8 JSON holding everything needed to
resume work, with the piece embedded so the original file is not needed.

```json
{
 "format": "tabsolver-project",
 "version": 1,
 "name": "Sample study.musicxml",
 "musicxml": "<?xml version='1.0' encoding='UTF-8'?>\r\n<score-partwise version=\"4.0\">...",
 "instrument": {
  "preset": "guitar",
  "tuning": "E2 A2 D3 G3 B3 E4",
  "frets": 19,
  "capo": 0,
  "open_reach": 5,
  "barre_reach": 4,
  "octave_shift": null
 },
 "part": 0,
 "pins": {"0": [2, 5]}
}
```

| Key | Rule on reading (`load_project`) |
| --- | --- |
| `format` | Must be `"tabsolver-project"` |
| `version` | Integer; above 1 → "made by a newer version of Tab Solver." |
| `name` | String: the display name of the original file |
| `musicxml` | String: the whole uncompressed MusicXML of the piece (the session's normalised copy) |
| `instrument` | Object validated by `InstrumentConfig.from_dict` (unknown keys ignored) |
| `part` | Integer ≥ 0 |
| `pins` | Object: keys are ASCII digit strings (note ids, at most 9 digits), values `[string, fret]` integers 0–999 |

Anything else → "not a Tab Solver project file." On opening, the embedded piece goes
through the normal MusicXML path; pins that no longer fit the instrument are dropped with a
notice, and the project's instrument becomes the session's (and is saved to settings).

To change the format: bump `_VERSION` in `src/tabapp/project.py`, keep reading version 1,
and extend `tests/app/test_project.py`.
