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
| 409 | A command made for another version of the music (`revision`, see below) | `The piece changed. Try again.` |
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
     "scanner": {...}, "display": {"show_notation": false}}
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
`scan.state == "running"`. Which program reads it (homr or Audiveris) is decided by
`engine_order` in `src/tabapp/scan.py` from the file type, `scanner.engine` and the programs
found. Scan refusals: `A scan is already running.`; `Scanning needs one of the free programs
homr or Audiveris, and neither was found on this computer. Install one, then try again.
(Scanner… shows where Tab Solver looks.)`; `The scanner is set to always use <program>, which
was not found on this computer. Install it, or choose another setting under Scanner….`;
`The scanner could not be started: <reason>` (the state stays `idle`); `Tab Solver is
closing.` (after the session was closed).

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

### Commands for a version of the music: `revision`

The commands that name notes or act on the music as drawn (`POST /api/pin`, `/api/unpin`,
`/api/clear-pins`, `/api/edit`, `/api/undo`, `/api/redo`, `/api/external/load`) may carry
`"revision": <document.revision the page last drew>` in their JSON body. When the music has
changed since (a scan result, a MuseScore load or a correction arrived), the command is
refused with status **409** (`StaleError`, a `SessionError`) and nothing changes:

```
POST /api/edit
{"op": "delete", "note_id": 4, "revision": 6}
409 {"error": "The piece changed. Try again."}
```

The page then fetches `GET /api/state` and redraws. Without `revision` (an empty body, or
a caller such as a test or the bridge) no check is made; a value that is not the current
revision as a JSON integer is refused the same way.

### POST /api/pin

Forces one note onto a string and fret (fret relative to the capo) and re-solves.
All three values must be JSON integers. Optional `revision` (above).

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
Optional `revision`.

```
POST /api/unpin
{"note_id": 0}
200 <view>
```

### POST /api/clear-pins

Removes every pin and re-solves. Body: `{}`, `{"revision": n}` or empty.

```
POST /api/clear-pins
200 <view>
```

### POST /api/display

Changes how the piece is shown. The body is exactly `{"show_notation": true}` or
`{"show_notation": false}`: show or hide the sheet music above the tab. The value must be a
JSON `true`/`false` and no other key may be present; anything else is refused with
`That display setting is not valid.` Works with or without an open piece; nothing is
re-read or re-solved. The choice is saved in `settings.json` and comes back as
`display.show_notation` in every view.

```
POST /api/display
{"show_notation": true}
200 <view>        (display == {"show_notation": true})

POST /api/display
{"show_notation": "yes"}
400 {"error": "That display setting is not valid."}
```

### POST /api/scan-engine

Chooses which program reads scanned pages: `Session.set_scan_engine`. The body is
`{"engine": "auto"}`, `{"engine": "homr"}` or `{"engine": "audiveris"}` (`ENGINE_CHOICES` in
`src/tabapp/scan.py`). `"auto"` lets homr read pictures and Audiveris read PDFs, each with
the other as its fallback; a program's id means only that program is ever tried. Anything
else is refused with `That scanner setting is not valid.` The choice is saved in
`settings.json`, comes back as `scanner.engine`, and does not affect a scan that is
already running. Only the choice travels here, never a program's location.

```
POST /api/scan-engine
{"engine": "homr"}
200 <view>        (scanner.engine == "homr")

POST /api/scan-engine
{"engine": "both"}
400 {"error": "That scanner setting is not valid."}
```

### POST /api/edit

Makes one correction to the open piece's music (fixing scanner mistakes): `Session.edit`,
checked by `parse_correction` in `src/tabapp/corrections.py`, carried out on the session's
copy of the file by `src/tabsolver/musicxml_edit.py`. The body is one JSON object with
exactly the keys of its `op`, plus the optional `revision` (see above):

| `op` | Other keys | Does |
| --- | --- | --- |
| `"key"` | `fifths`: int, -7 … 7 | One key signature for the whole part. Accidentals are read as printed under the old key first, so a note read as a plain F becomes F♯ in one sharp, and a printed natural stays natural |
| `"clef"` | `clef`: `"treble"`, `"treble8"` or `"bass"` | One clef for staff 1 of the whole part; every note keeps its place on the staff (so its written pitch changes) |
| `"move"` | `note_id`, `steps`: -7, -1, 1 or 7 | Moves the note (its whole tie chain) a line/space or an octave; its printed accidental goes |
| `"accidental"` | `note_id`, `accidental`: `null`, `"sharp"`, `"flat"` or `"natural"` | Sets or removes the note's printed accidental; later notes on that line in the bar follow, as in print |
| `"delete"` | `note_id` | Removes the note; a lone note becomes a rest of the same length, so nothing else moves |
| `"add"` | `note_id`, `direction`: `"above"` or `"below"` | Adds a chord note a third above or below, with the note's length, voice and stem |

After a correction the pitches it affects are worked out again from the clef, key
signature and printed accidentals (each staff has its own accidentals); a note the
correction does not reach keeps its pitch exactly, even where the file's stored pitch
disagrees with its signs. A correction that would change nothing (the key or clef the
piece already has, the accidental the note already prints) returns the view unchanged and
adds no history (`focus_note` still names the note, so its popover stays open).
Choosing one key or clef for a piece that had key (or clef) changes adds the notice
`This piece had key changes. It now has one key signature throughout; Undo brings them
back.` (or `This piece had clef changes. It now has one clef throughout; Undo brings them
back.`). All-or-nothing like every command: the edited file is read and solved
before anything changes; an unexpected failure is `That correction could not be made.`
Pins follow their notes through the edit (a deleted note's pin goes; when two notes become
one, because an edit joined two tie chains, the pin of the lower old id wins; a pin that no
longer fits is dropped with the usual notice). The state before it goes on the undo
history (`edits`; at most 50), the redo history is cleared, `document.revision` rises by
one, and `focus_note` / `focus_only` say which note to keep selected. When
`display.show_notation` is off, the first correction of a document adds the notice
`Turn on "Show sheet music" to see what you are correcting.`
A correction that makes the open part's linked tab staff a plain copy of the notes folds it
away (each note is then read once); the pins are cleared, `focus_note` is `null`, and the notice is
`This change made the tab staff a copy of the notes, so each note is now read once.`,
followed by `The pins were cleared, because they no longer pointed at the same notes.`
when there were pins.

| Problem | Message |
| --- | --- |
| No document | `Open a piece first.` |
| Unknown `op`, missing or extra keys, wrong types or values | `That correction is not valid.` |
| `note_id` is not a note of the part (a tie continuation has no id of its own) | `That note is not in this piece.` |
| The sheet music of the piece could not be read (`score.notation` is null) | `This piece cannot be corrected here.` |
| Adding to a grace note | `A note cannot be added to a grace note.` |
| Adding a note the chord already has (same line and octave) | `That chord already has this note.` |
| Moving outside octaves 0 to 9 | `That note cannot go any lower.` / `That note cannot go any higher.` |
| A body that is not a JSON object | `Bad request.` |
| `revision` is not the current one (status 409) | `The piece changed. Try again.` |

```
POST /api/edit
{"op": "move", "note_id": 12, "steps": 1}
200 <view>        (edits == {"count": 1, "can_undo": true, "can_redo": false}, focus_note == 12)

POST /api/edit
{"op": "key", "fifths": 9}
400 {"error": "That correction is not valid."}
```

### POST /api/undo

Goes back to the piece (file and pins) as it was before the last correction, re-reads and
re-solves it; the current state goes on the redo history. With nothing to undo it returns
the view unchanged. Body: `{}`, `{"revision": n}` or empty.

```
POST /api/undo
200 <view>        (edits.can_redo == true)
```

### POST /api/redo

Makes the last undone correction again (restores the file and pins it left). With nothing
to redo it returns the view unchanged. Body: `{}`, `{"revision": n}` or empty.

```
POST /api/redo
200 <view>
```

### POST /api/external/start

**Edit in MuseScore…**: `Session.start_external_edit`. Converts the open piece to
`<work dir>/musescore-<n>/Tab Solver edit.mscz` with MuseScore's headless converter (5–7 s;
the session lock is not held meanwhile and `external.state` is `"starting"`), then opens
MuseScore's window on that file and answers with `external.state == "open"`. A second call
while a hand-off is starting or open returns the view unchanged. Body: `{}` or empty; no
path is ever sent: the files are the session's own.

Refusals: `Open a piece first.`; `Editing in MuseScore needs the free program MuseScore
Studio, which was not found on this computer. Install it, then try again.`; `MuseScore could
not convert the piece.`; `MuseScore took too long and was stopped.`; `MuseScore could not be
started: <reason>`; `MuseScore could not be opened.` (an unexpected failure, logged with its
traceback); `Tab Solver is closing.` After a refusal the state is `"idle"`.

While a hand-off is `starting` or `open` the piece cannot be corrected here:
`POST /api/edit`, `/api/undo` and `/api/redo` are refused with `The piece is open in MuseScore. Load your changes or click Done before correcting it here.`
(`edits.locked`); pins still work. A part change ends the hand-off.

```
POST /api/external/start
200 <view>        (external.state == "open")
```

### GET /api/external

The hand-off alone (`Session.external_status`), for polling every 2 seconds while
`external.state` is not `"idle"`. Never consumes notices.

```
GET /api/external
200 {"state": "open", "changed": true, "message": "Editing in MuseScore. Save there with Ctrl+S, then load your changes here.",
     "done_label": "Done without loading"}
```

### POST /api/external/load

**Load changes**: `Session.load_external_edit`. Converts the saved `.mscz` back to
`back-<k>.musicxml` in the same folder (seconds, without the lock) and loads it as the open
piece exactly as a correction is loaded: all-or-nothing, one entry in the undo history
(`edits`), redo cleared, `document.revision` + 1, the document's name, kind and scan stay.
Pins are cleared (note ids cannot be matched across an outside edit), with the notice
`Loaded your changes from MuseScore. Pins were cleared because the notes may have
changed.` (the second sentence only when there were pins). The hand-off stays open. When
MuseScore's file has fewer parts than the part shown, part 1 is shown instead, with the
notice `MuseScore's file has fewer parts; showing part 1.` (undo brings back the part too).
Optional body `{"revision": n}` (see above).

Refusals: `Nothing is being edited in MuseScore.`; `No saved changes were found. In
MuseScore press Ctrl+S, then try again.`; `Your changes are already being loaded.`; the
converter's refusals above; `MuseScore's result could not be read: <reason>`. Nothing
changes after a refusal.

```
POST /api/external/load
200 <view>        (edits.can_undo == true, external.changed == false)
```

### POST /api/external/end

**Done**: `Session.end_external_edit`. The state goes back to `"idle"` and the app forgets
the file; MuseScore is not touched (closing it is the player's business). Harmless when
idle. Opening another piece (also a scan result), changing the part and closing the app end
the hand-off too. Whenever a hand-off ends with a save not yet loaded (`external.changed`),
except on closing, the notice `Changes saved in MuseScore were not loaded.` says so.

```
POST /api/external/end
200 <view>        (external.state == "idle")
```

### GET /api/export

Downloads the open piece. `format` is one of `EXPORT_FORMATS` in `src/tabapp/session.py`:

| `format` | File name | Content-Type |
| --- | --- | --- |
| `musicxml` | `<stem>.tab.musicxml` | `application/vnd.recordare.musicxml+xml` |
| `text` | `<stem>.tab.txt` | `text/plain; charset=utf-8` |
| `project` | `<stem>.tabproj` | `application/octet-stream` |

`<stem>` is the document name without its last suffix. The `musicxml` file is the score
with a tab staff added below the open part (`write_tab`): the notes keep their staff without
string or fret numbers, and every placed note is written again on the tab staff with its
string and fret. A note that could not be placed is left off the tab staff.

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

There is deliberately **no** route to set a scanner's or MuseScore's location: a route that
stores the path of a program the app later runs would be the riskiest thing the server could
expose (`POST /api/scan-engine` takes one of three fixed words, never a path; `/api/scanner`
is deliberately not a route). See `Bridge.choose_scanner` and `Bridge.choose_musescore` below and
[DECISIONS.md](DECISIONS.md).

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
| `notices` | list of strings | One-time messages (e.g. `Removed 1 pin that no longer fits.`; after a scan: one program could not read the page so the other did, several movements, skipped pages, a small picture, staves without a clef, bars the scanner lost). Returned once, then cleared |
| `scan` | object | State of the background scan |
| `scanner` | object | The scanning programs (homr and Audiveris), whether each was found, and which one reads pages |
| `display` | object | How the piece is shown (the player's choice, saved in `settings.json`) |
| `display.show_notation` | bool | Draw the sheet music above the tab (the **Show sheet music** switch). Default `false` |
| `edits` | object | The history of corrections to the open piece (see [POST /api/edit](#post-apiedit)); cleared when a document opens or the part changes |
| `edits.count` | int | Corrections that can be undone (the undo history holds at most 50) |
| `edits.can_undo` | bool | **Undo** is possible |
| `edits.can_redo` | bool | **Redo** is possible (an undone correction, until a new correction is made) |
| `edits.locked` | bool | True while a MuseScore hand-off is `starting` or `open`: corrections, undo and redo are refused (the page disables them) |
| `edits.locked_reason` | string or null | `The piece is open in MuseScore. Load your changes or click Done before correcting it here.` while locked, else `null` |
| `external` | object | The "Edit in MuseScore" hand-off (see [below](#external)) |
| `focus_note` | int or null | One-shot, like `notices`: after a correction, the note the page keeps selected (its popover re-anchors to it): the same note after a move or an accidental change (its new id), the new note after an add; after a delete the note keyboard focus goes to (see `focus_only`); `null` after a key or clef change, undo and redo, and in every other view |
| `focus_only` | bool | One-shot: `true` only after a delete that left a neighbour: `focus_note` is then the nearest remaining note in the deleted note's column (by pitch), else the first note of the next column, and the page moves keyboard focus to it **without** opening its popover. `false` otherwise (after deleting the last note, `focus_note` is `null` and focus goes to the tab) |

### document

| Key | Type | Meaning |
| --- | --- | --- |
| `document.name` | string | Display name (file name, or `Sample study.musicxml`). Never used as a path |
| `document.kind` | string | `"musicxml"`, `"project"` or `"scan"` |
| `document.parts` | list of strings | One name per part (`<part-name>`, or `Part N` when blank) |
| `document.part` | int | Index of the part shown (0-based) |
| `document.has_original` | bool | True when the piece came from a scan, so `GET /api/original` works |
| `document.original_kind` | string or null | `"pdf"` (shown in a frame), `"image"` (shown as a picture), `"unsupported"` (a `.tif`/`.tiff` page, which the window cannot draw: the panel says `This image type cannot be previewed here.`), or `null` without a scan |
| `document.revision` | int | Counts the versions of the music loaded in this run: rises by one with each document opened (any kind: file, project, sample or scan) and with each correction, undo and redo; never on other commands |
| `document.id` | int | Which document is open: rises by one each time another document is loaded (a file, the sample, a project, a scan result) and when the part changes (every note id then means another note), never on corrections, undo, redo or a MuseScore load. When it changes the page closes the note popover and drops keyboard corrections still waiting |
| `document.original_revision` | int or null | The `revision` at which the open document was opened, when it came from a scan (else `null`). The page keys its cached scan preview on it, so two scans with the same file name never share a picture, and a correction does not reload the picture |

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
| `score.hints` | list of strings | Advice for the whole piece: `RANGE_HINT` ("Most notes are outside this instrument's range...") when more than half the notes are flagged out of range; and, for a scanned piece, up to two sentences from `bar_hints` in `src/tabapp/barcheck.py`: one naming the bars that do not add up to their time signature (the ones with `bar_check`), one naming the bars where probably only a rest was not read (not marked) |
| `score.notation` | object or null | The sheet music's whole-piece data (`build_notation` in `src/tabapp/notation.py`); `null` when the part as printed could not be read (the tab still works). Always sent, whether or not `display.show_notation` is on |

#### score.notation

The sheet music shows the file **as written** (spelling, octave, clef), whatever the Octave
and instrument settings. Staff positions count diatonic steps: 0 is the bottom line, 4 the
middle line, 8 the top line; below 0 and above 8 need ledger lines.

| Key | Type | Meaning |
| --- | --- | --- |
| `score.notation.clef` | object | The clef drawn on every system: the first staff-1 clef of the part (later clef changes are not drawn) |
| `score.notation.clef.sign` | string | `"G"`, `"F"` or `"C"` |
| `score.notation.clef.line` | int | Staff line the clef sits on, 1 = bottom (treble 2, bass 4, alto 3, tenor 4) |
| `score.notation.clef.octave_change` | int | `-1` for a treble clef with a small 8 below (guitar music), else usually 0 |
| `score.notation.clef.assumed` | bool | True when the file has no usable clef (scans often lose it, and a TAB or percussion clef says nothing about pitch); a treble clef is drawn muted |
| `score.notation.clef.label` | string | Words for the clef: `Treble clef`, `Treble clef, sounding an octave lower`, `Bass clef`, `Alto clef`, `Tenor clef`, …; when assumed `No clef in the file; treble clef assumed`, `Tab clef in the file; treble clef used` or `Percussion clef in the file; treble clef used` (the clef's tooltip) |
| `score.notation.clef.ottava` | int | `-1`: draw a small 8 under the clef (sounds an octave lower: guitar and bass-guitar music); `1`: an 8 over it; `0`: none. Any sign |
| `score.notation.key_positions` | object | Where a key signature's accidentals go on this clef |
| `score.notation.key_positions.sharps` | list of int | Staff positions of the sharps in order F C G D A E B (treble: `[8, 5, 9, 6, 3, 7, 4]`) |
| `score.notation.key_positions.flats` | list of int | Staff positions of the flats in order B E A D G C F (treble: `[4, 7, 3, 6, 2, 5, 1]`) |
| `score.notation.key` | int | The key signature at the start of the piece, in fifths (what the **Key signature** select shows) |
| `score.notation.key_choices` | list | The key signatures the player can choose, from 7 flats (`-7`) to 7 sharps (`7`) |
| `score.notation.key_choices[].fifths` | int | `-7` … `7` (the value sent as `fifths`) |
| `score.notation.key_choices[].label` | string | e.g. `No sharps or flats (C major / A minor)`, `1 sharp (G major / E minor)`, `3 sharps (A major / F♯ minor)`, `2 flats (B♭ major / G minor)` |
| `score.notation.clef_choice` | string | `"treble"`, `"treble8"`, `"bass"`, or `"other"` for any other clef and when the file has none (the select then shows a disabled `As in the file`) |
| `score.notation.clef_hint` | string or null | Shown under the Clef select: `With Octave on Auto, "Treble" and "Treble, sounding an octave lower (guitar)" give the same tab; the choice only changes how the music is drawn.` when the instrument reads plain treble an octave down (every preset, and custom tunings), Octave is Auto and the open part has no `<transpose>`; else `null` (a part with a `<transpose>`, as every MusicXML export has, keeps its octave whatever its clef, so there the clef change moves the tab) |
| `score.notation.clef_choices` | list | The clefs the player can choose |
| `score.notation.clef_choices[].id` | string | `"treble"`, `"treble8"` or `"bass"` (the value sent as `clef`) |
| `score.notation.clef_choices[].label` | string | `Treble`, `Treble, sounding an octave lower (guitar)`, `Bass` |

#### score.moments[]

| Key | Type | Meaning |
| --- | --- | --- |
| `score.moments[].index` | int | Position in the list, 0, 1, 2, … (referenced by `score.flags[].moment`) |
| `score.moments[].measure` | string | MusicXML measure number of the moment's first note (an extra moment: of its rest or tie) |
| `score.moments[].beat` | string | Beat in the measure, 1-based: `"3"`, `"2.5"`, `"1.333"` (`format_beat`) |
| `score.moments[].onset` | float | Quarter notes from the start of the piece |
| `score.moments[].flag` | string or null | `"unplayable"` beats `"close_call"` beats `null`; colours the column |
| `score.moments[].flag_titles` | list of strings | Distinct titles of this moment's flags, so the column can be described in words |
| `score.moments[].bar_check` | string or null | For a scanned piece (`document.kind == "scan"`): the sentence about this column's bar when the bar does not add up to its time signature, e.g. `Bar 6: a voice adds up to 3 beats, not 4.` (`uneven_bars` in `src/tabapp/barcheck.py`, which also lists the bars that are never marked: pickup bars, the halves of a bar split by a repeat, bars sharing a number); the same on every column of the bar. The page puts "≠" after the bar's number, with the sentence as its tooltip. `null` for a bar that adds up, a bar where probably only a rest was not read, and every bar of a piece that was not scanned |
| `score.moments[].notes` | list | The notes that **start** here, by id (empty for an extra moment) |
| `score.moments[].extra` | bool | True for a column added for the sheet music where only a rest or a tie continuation begins: the tab draws nothing there, and with the sheet music off the page leaves it out. Always false when `score.notation` is null |
| `score.moments[].key` | int | Key signature in force, in fifths (2 = two sharps, -3 = three flats; 0 before any `<key>`, and without notation) |
| `score.moments[].key_change` | bool | True on the first moment of a measure whose key is printed there (the first measure, or a `<key>` in that measure) |
| `score.moments[].time` | list or null | `[beats, beat_type]` on the first moment of a measure where a time signature appears, else `null` |
| `score.moments[].rests` | list | Rests that begin here |
| `score.moments[].tied` | list | Noteheads that only continue a tie and begin here (no new note, so no fret number) |

Moments are in time order. Within one onset: an extra moment holding a rest first, then
grace-note moments, then the main moment; an extra moment holding only tie continuations
comes after the grace-note moments. Extra moments exist only where no (non-grace) note
starts; elsewhere the rests and tie continuations join that note's moment.

#### score.moments[].rests[] and score.moments[].tied[]

| Key | Type | Meaning |
| --- | --- | --- |
| `score.moments[].rests[].kind` | string | `"whole"`, `"half"`, `"quarter"`, `"eighth"`, `"16th"`, `"32nd"`, `"64th"` |
| `score.moments[].rests[].dots` | int | Dots after the rest |
| `score.moments[].rests[].row` | string | `"middle"` when its measure has one voice; with several, `"upper"` for the first voice and `"lower"` for the others |
| `score.moments[].rests[].whole_measure` | bool | A whole-bar rest (`<rest measure="yes">`, or a rest as long as the bar alone in its voice): drawn as a whole rest |
| `score.moments[].rests[].centered` | bool | Draw it in the middle of its bar instead of in its column (whole-bar rests) |
| `score.moments[].tied[].position` | int | Staff position |
| `score.moments[].tied[].head` | string | `"whole"` (open, no stem), `"half"` (open) or `"filled"` |
| `score.moments[].tied[].stem` | string or null | `"up"`, `"down"`, or `null` (whole notes) |
| `score.moments[].tied[].stem_span` | int or null | See `notation.stem_span` below |
| `score.moments[].tied[].stem_to` | int or null | See `notation.stem_to` below |
| `score.moments[].tied[].flags` | int | Flags on the stem (eighth 1 … 64th 4) |
| `score.moments[].tied[].dots` | int | Dots |
| `score.moments[].tied[].dot_shift` | int | See `notation.dot_shift` below |
| `score.moments[].tied[].tie_out` | bool | Another tie leaves this head too |
| `score.moments[].tied[].tie_side` | string | `"over"` or `"under"`: the side the arriving (and any leaving) tie arc bends to |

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
| `score.moments[].notes[].notation` | object or null | Its notehead in the sheet music, from the written element that starts the note (the first of its tie chain); `null` without notation |

#### score.moments[].notes[].notation

| Key | Type | Meaning |
| --- | --- | --- |
| `score.moments[].notes[].notation.position` | int | Staff position of the written pitch on the clef (E4 on a treble staff is 0, B4 4, F5 8, C4 -2) |
| `score.moments[].notes[].notation.head` | string | `"whole"` (open, no stem), `"half"` (open, stem) or `"filled"` |
| `score.moments[].notes[].notation.stem` | string or null | `"up"` or `"down"`: the file's direction; else up for grace notes; else, in a measure with several voices, up for the first voice and down for the others; else away from the note furthest from the middle line. `null` for whole notes |
| `score.moments[].notes[].notation.stem_span` | int or null | The notes of a chord share one stem, drawn by the head at its root (the lowest for an up stem, the highest for a down stem) with `stem_span` = staff positions from that head to the chord's other end (0 for a single note). The other heads have `null` and draw no stem or flags. Grace notes never share a stem: each has its own column |
| `score.moments[].notes[].notation.stem_to` | int or null | Staff position where the stem ends (set with `stem_span`): 7 positions past the chord's far head (5 for a grace note), and at least at the middle line (4), as in printed music. The flags hang from there |
| `score.moments[].notes[].notation.flags` | int | eighth 1, 16th 2, 32nd 3, 64th 4, else 0; grace notes 1 |
| `score.moments[].notes[].notation.dots` | int | Dots |
| `score.moments[].notes[].notation.dot_shift` | int | Staff positions the dots sit above the head: 1 for a head on a line (dots go in the space above), 0 for a head in a space |
| `score.moments[].notes[].notation.accidental` | string or null | `"sharp"`, `"flat"`, `"natural"`, `"double-sharp"`, `"double-flat"` or `null`. A file that prints accidentals (`<accidental>`) is followed exactly; otherwise they are worked out from the key signature and the accidentals earlier in the bar (per step and octave). A note tied over the bar line gets none, but keeps its alteration in force on its line for that bar (so a plain F after a tied-over F♯ shows a natural) |
| `score.moments[].notes[].notation.tie_out` | bool | A tie leaves this head (drawn as a short arc to the right; the continuation's head in a later column gets one from the left) |
| `score.moments[].notes[].notation.tie_side` | string | `"under"` or `"over"`: ties bend away from the stem (under an up stem, over a down stem); without a stem, under below the middle line and over from it up |
| `score.moments[].notes[].notation.grace` | bool | A grace note (drawn at 65 % size) |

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
| `scan.message` | Progress text while running (`progress_message` in `src/tabapp/scan.py`; it starts with `Second try, for a curved page. ` while Audiveris reads a page that bends a second time, and is `<program> could not read this page. Trying <other program>…` when the fallback starts); the error text on error (first line `The scanner did not find any music in this file.`, `The scanner took too long and was stopped.`, `The scanner could not be started: <reason>`, `The scanner stopped before it had read the whole file.` (homr exited with an error after writing something) or `homr stopped with an error.`). An error's first line is the sentence for the player; further lines are an optional second sentence (no staff lines found) and up to 8 of the scanner's last output lines, without stack traces |
| `scan.file` | Display name of the file being scanned |

### scanner

Everything the Scanner dialog shows, with its texts; the page lays it out and adds only the
**Choose location…** button of each program (in the app window).

| Key | Meaning |
| --- | --- |
| `scanner.engine` | Which program reads pages: `"auto"`, `"homr"` or `"audiveris"` (set by `POST /api/scan-engine`) |
| `scanner.choices` | The three settings, in menu order |
| `scanner.choices[].id` | The value sent as `engine` |
| `scanner.choices[].label` | What the menu shows: `Automatic: homr for pictures, Audiveris for PDFs`, `Always homr`, `Always Audiveris` |
| `scanner.programs` | One entry per program, homr first |
| `scanner.programs[].id` | `"homr"` or `"audiveris"` (the argument of `Bridge.choose_scanner`) |
| `scanner.programs[].name` | `homr` or `Audiveris` (`ENGINE_NAMES`) |
| `scanner.programs[].found` | True when `find_homr` / `find_audiveris` finds the program now |
| `scanner.programs[].path` | The location the player chose, or `""` for automatic |
| `scanner.programs[].status` | `<name> found` or `<name> not found` |
| `scanner.programs[].location` | The line under the status: the chosen location, else `Found automatically` when found, else `""` (no line) |
| `scanner.programs[].about` | One or two sentences on what the program reads best and how it is installed |
| `scanner.programs[].link_label` | `About homr` / `Get Audiveris` |
| `scanner.programs[].download_url` | `HOMR_URL` / `AUDIVERIS_URL` |
| `scanner.found` | True when at least one program is found, so scanning is possible at all |

### external

The hand-off to MuseScore Studio (`Session.start_external_edit` and friends; see
[ARCHITECTURE.md](ARCHITECTURE.md#editing-in-musescore)). The first three keys are also
what `GET /api/external` returns, with `external.done_label`.

| Key | Meaning |
| --- | --- |
| `external.state` | `"idle"`, `"starting"` (converting the piece for MuseScore, 5–7 s) or `"open"` (MuseScore's window was opened on it) |
| `external.changed` | True while `open` when the hand-off file was saved since the app wrote it or last loaded it (its modification time changed) |
| `external.done_label` | The **Done** button's text: `Done`, or `Done without loading` while `changed` |
| `external.starting_message` | `Opening the piece in MuseScore…`: the page shows it at once while its start command is on its way, before the server says `starting` |
| `external.message` | The banner sentence for the state: `""`, `Opening the piece in MuseScore…`, or `Editing in MuseScore. Save there with Ctrl+S, then load your changes here.` |
| `external.program` | `"MuseScore"` |
| `external.found` | True when `find_musescore` finds the program now |
| `external.path` | The location the player chose, or `""` for automatic |
| `external.download_url` | `MUSESCORE_URL`, the MuseScore download page |

### Example: the sample piece, one moment

Real output (`Session().open_sample()`, the last of 12 moments; the written B5 sits above
the top line, while `name` is the sounding B4):

```json
{
  "index": 11, "measure": "4", "beat": "3", "onset": 14.0,
  "flag": "unplayable", "flag_titles": ["Held note released"],
  "notes": [{
    "id": 14, "name": "B4", "duration": 2.0, "grace": false, "placed": true,
    "string": 1, "fret": 7, "finger": 4, "pinned": false,
    "alternatives": [
      {"string": 1, "fret": 7, "extra": 0.0, "current": true},
      {"string": 2, "fret": 12, "extra": 0.5, "current": false},
      {"string": 3, "fret": 16, "extra": 0.9, "current": false}
    ],
    "notation": {"position": 11, "head": "half", "stem": "up", "stem_span": 0, "stem_to": 18,
                 "flags": 0, "dots": 0, "dot_shift": 0, "accidental": null, "tie_out": false,
                 "tie_side": "under", "grace": false}
  }],
  "extra": false, "key": 0, "key_change": false, "time": null, "rests": [], "tied": []
}
```

and an extra moment, where the C5 tied over from bar 2 continues (no fret number there):

```json
{"index": 6, "measure": "3", "beat": "1", "onset": 8.0, "flag": null, "flag_titles": [],
 "notes": [], "extra": true, "key": 0, "key_change": false, "time": null, "rests": [],
 "tied": [{"position": 5, "head": "filled", "stem": "down", "stem_span": 0, "stem_to": -2,
           "flags": 0, "dots": 0, "dot_shift": 0, "tie_out": false, "tie_side": "over"}]}
```

and its `stats`: `{"notes": 15, "placed": 15, "unplaced": 0, "released": 1, "unplayable": 1,
"close_calls": 0, "cost": 5.79, "solve_ms": 3}`.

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
| `choose_scanner(engine)` | `engine` is `"homr"` or `"audiveris"` (default); anything else is refused with `That scanner is not known.` before a dialog opens. Native Open dialog for `*.exe`, then `Session.set_scanner_path(engine, path)` (saved in settings) | the view; `null` when cancelled; `{"error"}` |
| `choose_musescore()` | Native Open dialog for `*.exe`, then `Session.set_musescore_path` (saved in settings) | the view; `null` when cancelled; `{"error"}` |
| `open_external(url)` | Opens `url` in the web browser, but only if it equals `AUDIVERIS_URL`, `HOMR_URL` or `MUSESCORE_URL` | `true`/`false` |

In browser mode there is no bridge: Open uses a file input and `POST /api/open`, Export
uses a download link to `GET /api/export`, and the scanner and MuseScore dialogs say to use
the desktop app (or the `AUDIVERIS_EXE` / `HOMR_EXE` / `MUSESCORE_EXE` environment variable) to
change a program's location.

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
When the project's part has a linked tab staff that is folded away on opening, the project
was saved with every note of that part counted twice, so all its pins are cleared, with the
notice
`The pins of this project were cleared, because it was saved before Tab Solver read its tab staff.`
A tab staff folded away in another part leaves the pins alone: that part's notes are not
the project's.

To change the format: bump `_VERSION` in `src/tabapp/project.py`, keep reading version 1,
and extend `tests/app/test_project.py`.
