"""Static checks on the page files in ``web_dir()``: present, wired up, self-contained, safe."""

import re
import shutil
import subprocess

import pytest

from tabapp.resources import web_dir

PAGE_FILES = ("index.html", "style.css", "api.js", "tabview.js", "notationview.js", "app.js")
REQUIRED_IDS = ("open-button", "sample-button", "export-menu", "instrument-form", "tab", "flags",
                "status", "scan-overlay", "note-popover", "original-panel", "notation-toggle",
                "music-panel", "clef-select", "key-select", "undo-button", "redo-button", "fix-note",
                "musescore-button", "musescore-dialog", "external-banner")
JS_FILES = ("api.js", "tabview.js", "notationview.js", "app.js")
URL = re.compile(r"https?://[^\s\"'<>)]+")
# Building markup from strings would let a file name or message from a user's file run as HTML.
UNSAFE_JS = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(")


def _text(name: str) -> str:
    return (web_dir() / name).read_text(encoding="utf-8")


def _all_page_files():
    return sorted(p for p in web_dir().iterdir() if p.is_file())


def test_page_files_exist():
    for name in PAGE_FILES:
        assert (web_dir() / name).is_file(), name


def test_index_has_token_meta_and_required_ids():
    html = _text("index.html")
    assert '<meta name="app-token" content="{{TOKEN}}">' in html
    for element_id in REQUIRED_IDS:
        assert len(_id_matches(html, element_id)) == 1, element_id


def _id_matches(html: str, element_id: str) -> list[str]:
    # The look-behind keeps id="tab" from matching data-id="tab" or aria-id="tab".
    return re.findall(rf'(?<![\w-])id="{re.escape(element_id)}"', html)


def test_every_id_the_scripts_use_exists_once():
    html = _text("index.html")
    used = set()
    for name in JS_FILES:
        used.update(re.findall(r'(?:byId|getElementById)\(\s*"([^"]+)"\s*\)', _text(name)))
    assert used, "no element lookups found; has the lookup helper been renamed?"
    for element_id in sorted(used):
        assert len(_id_matches(html, element_id)) == 1, element_id


def test_no_external_resources():
    for path in _all_page_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for url in URL.findall(text):
            # Only XML namespace URIs; the Audiveris link comes from the view.
            assert url.startswith("http://www.w3.org/"), (path.name, url)


def test_scripts_are_modules():
    html = _text("index.html")
    assert re.search(r'<script\s+type="module"\s+src="app\.js"\s*>\s*</script>', html)
    app = _text("app.js")
    assert re.search(r'from\s+"\./api\.js"', app)
    assert re.search(r'from\s+"\./tabview\.js"', app)


def test_no_inline_scripts_or_handlers():
    # The server's Content-Security-Policy blocks them, so they would silently not run.
    html = _text("index.html")
    for tag in re.findall(r"<script\b[^>]*>", html):
        assert 'src="' in tag, tag
    assert not re.search(r"\son[a-z]+\s*=", html)


@pytest.mark.parametrize("name", JS_FILES)
def test_scripts_build_no_markup_from_strings(name):
    text = _text(name)
    for word in UNSAFE_JS:
        assert word not in text, (name, word)


@pytest.mark.parametrize("name", JS_FILES)
def test_scripts_parse(name):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    # node --check would treat a .js file as CommonJS; feed it as a module through stdin.
    result = subprocess.run([node, "--check", "--input-type=module"], input=_text(name),
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr


def test_page_files_are_flat():
    # The server serves only plain files directly inside web_dir().
    assert not [p.name for p in web_dir().iterdir() if p.is_dir()]


# --- final fix wave ---

def _input_attrs(html: str, element_id: str) -> dict[str, str]:
    tag = re.search(rf'<input\b[^>]*\bid="{element_id}"[^>]*>', html, re.S)
    assert tag, element_id
    return dict(re.findall(r'(\w+)="([^"]*)"', tag.group(0)))


def test_number_inputs_use_the_model_limits():
    # Item P: the page offers exactly what InstrumentConfig accepts.
    from tabapp.instrument_config import FRETS_RANGE, REACH_RANGE

    html = _text("index.html")
    frets = _input_attrs(html, "frets")
    assert (int(frets["min"]), int(frets["max"])) == FRETS_RANGE
    for element_id in ("open_reach", "barre_reach"):
        reach = _input_attrs(html, element_id)
        assert (int(reach["min"]), int(reach["max"])) == REACH_RANGE, element_id
    capo = _input_attrs(html, "capo")
    assert (int(capo["min"]), int(capo["max"])) == (0, FRETS_RANGE[1] - 1)


def test_octave_select_offers_every_value_the_model_accepts():
    from tabapp.instrument_config import OCTAVE_RANGE

    html = _text("index.html")
    select = re.search(r'<select id="octave_shift"[^>]*>(.*?)</select>', html, re.S).group(1)
    options = re.findall(r'<option value="([^"]+)">([^<]+)</option>', select)
    lo, hi = OCTAVE_RANGE
    assert {v for v, _ in options} == {"auto"} | {str(n) for n in range(lo, hi + 1)}
    assert options == [("auto", "Auto"), ("3", "Up 3 octaves"), ("2", "Up 2 octaves"),
                       ("1", "Up 1 octave"), ("0", "As written"), ("-1", "Down 1 octave"),
                       ("-2", "Down 2 octaves"), ("-3", "Down 3 octaves")]


def test_problems_badge_is_red_only_for_unplaced_notes():
    # Item Q: a released held note is placed, so it is a warning, not an error.
    app = _text("app.js")
    badge = re.search(r'flagsBadge\.classList\.toggle\("is-warning",\s*([^;]+);', app).group(1)
    assert "stats.unplaced === 0" in badge and "unplayable" not in badge


def test_original_panel_follows_revision_and_kind():
    # Item H: the cache key and the URL come from document.revision; TIFF gets a sentence.
    app = _text("app.js")
    body = re.search(r"function renderOriginal\(v\) \{(.*?)\n\}", app, re.S).group(1)
    # original_revision, not revision: a correction raises the revision but keeps the page.
    assert "doc.original_revision" in body and "doc.name" not in body
    assert "doc.revision" not in body
    assert '"unsupported"' in body and "This image type cannot be previewed here." in body


# --- the sheet music ---

def test_notation_toggle_is_a_labelled_checkbox_switch():
    html = _text("index.html")
    label = re.search(r'<label class="switch">(.*?)</label>', html, re.S)
    assert label, "the switch is not a <label>"
    tag = re.search(r'<input\b[^>]*\bid="notation-toggle"[^>]*>', label.group(1)).group(0)
    assert 'type="checkbox"' in tag and 'role="switch"' in tag
    assert "disabled" not in tag and "tabindex" not in tag
    assert ">Show sheet music<" in label.group(1)
    # In the header, after the document name.
    header = re.search(r'<header class="topbar">(.*?)</header>', html, re.S).group(1)
    assert header.index('id="doc-name"') < header.index('id="notation-toggle"')


def test_notationview_is_imported_by_tabview_only():
    assert re.search(r'from\s+"\./notationview\.js"', _text("tabview.js"))
    assert "notationview" not in _text("app.js")
    # Pure drawing: no requests, no page state, no element lookups by id.
    view = _text("notationview.js")
    for word in ("fetch(", "getElementById", "localStorage", "./api.js", "./app.js"):
        assert word not in view, word


def _section(html: str, element_id: str) -> str:
    """The markup of the element with ``element_id`` up to its matching closing tag (no nesting of the same tag)."""
    tag = re.search(rf'<(\w+)\b[^>]*\bid="{element_id}"', html)
    assert tag, element_id
    end = html.index(f"</{tag.group(1)}>", tag.start())
    return html[tag.start():end]


def test_fix_this_note_controls():
    html = _text("index.html")
    fix = _section(html, "fix-note")
    assert ">Fix this note<" in fix
    labels = re.findall(r'aria-label="([^"]+)"', fix)
    for label in ("Move up one step", "Move down one step", "Move up an octave", "Move down an octave",
                  "Sharp", "Flat", "Natural", "No accidental"):
        assert label in labels, label
    for text in (">Add note above<", ">Add note below<", ">Delete note<", ">♯<", ">♭<", ">♮<", ">None<",
                 ">8va ▲<", ">8va ▼<", ">▲<", ">▼<"):
        assert text in fix, text
    assert fix.count('aria-pressed="false"') == 4
    # Inside the note popover, after the alternatives.
    popover = html[html.index('id="note-popover"'):]
    assert popover.index('id="popover-rows"') < popover.index('id="fix-note"') < popover.index('id="popover-close"')


def test_music_panel_is_in_the_left_panel_under_the_instrument():
    html = _text("index.html")
    left = _section(html, "instrument-panel")
    assert left.index('id="instrument-form"') < left.index('id="music-panel"')
    music = _section(html, "music-panel")
    assert ">Music<" in music and ">Clef<" in music and ">Key signature<" in music
    assert ">Undo<" in music and ">Redo<" in music


def test_page_sends_the_correction_commands():
    app = _text("app.js")
    assert re.search(r'post\("/api/edit",', app)
    assert 'post("/api/undo"' in app and 'post("/api/redo"' in app
    for op in ('op: "move"', 'op: "accidental"', 'op: "delete"', 'op: "add"', 'op: "key"', 'op: "clef"'):
        assert op in app, op
    # The view says which note to keep selected, and which clef and key to show.
    for word in ("focus_note", "clef_choices", "key_choices", "clef_choice", "edits.can_undo",
                 "edits.can_redo", "ctrlKey", "shiftKey", '"Delete"', '"ArrowUp"', '"ArrowDown"'):
        assert word in app, word


def _function(js: str, name: str) -> str:
    match = re.search(rf"function {name}\([^)]*\) \{{(.*?)\n\}}", js, re.S)
    assert match, name
    return match.group(1)


def test_held_keys_do_not_pile_up_corrections():
    app = _text("app.js")
    for name in ("onPopoverKey", "onHistoryKey"):
        assert "event.repeat" in _function(app, name), name
    # At most one keyboard correction waits; extras are dropped.
    assert "keyWaiting" in _function(app, "queueKey")


def test_commands_name_the_revision_they_were_made_for():
    app = _text("app.js")
    for path in ("/api/pin", "/api/unpin", "/api/clear-pins", "/api/edit", "/api/undo", "/api/redo",
                 "/api/external/load"):
        calls = re.findall(rf'post\("{re.escape(path)}"[^)]*\)', app)
        assert calls and all("revision" in c or "withRevision" in c for c in calls), (path, calls)
    # A refused stale command fetches the state again; another document closes the popover.
    assert "error.stale" in _function(app, "runCommand") and "getState" in _function(app, "runCommand")
    assert "document.id" in app or "doc.id" in app
    assert "stale" in _text("api.js") and "409" in _text("api.js")


def test_delete_moves_focus_without_the_popover_and_disabled_history_buttons_do_nothing():
    app = _text("app.js")
    assert "focus_only" in app
    history = _function(app, "stepHistory")
    assert "can_undo" in history and "return;" in history.split("runCommand")[0]


def test_clef_hint_comes_from_the_view():
    html = _text("index.html")
    music = _section(html, "music-panel")
    assert music.index('id="clef-select"') < music.index('id="clef-hint"') < music.index('id="key-select"')
    assert "clef_hint" in _text("app.js")


def test_page_sends_the_display_command():
    app = _text("app.js")
    assert re.search(r'post\("/api/display",\s*\{\s*show_notation:', app)
    assert "showNotation:" in app and "display.show_notation" in app


# --- Edit in MuseScore ---

def test_musescore_controls():
    html = _text("index.html")
    music = _section(html, "music-panel")
    button = re.search(r'<button\b[^>]*\bid="musescore-button"[^>]*>([^<]*)</button>', music)
    assert button and button.group(1) == "Edit in MuseScore…"
    dialog = _section(html, "musescore-dialog")
    assert 'role="dialog"' in html[html.index('id="musescore-dialog"') - 80:html.index('id="musescore-dialog"') + 200]
    assert ">MuseScore<" in dialog and ">Get MuseScore<" in dialog and ">Choose location…<" in dialog
    assert ("For changes the built-in tools cannot make (rhythm, missing notes, bar lines), Tab Solver can "
            "open the piece in the free program MuseScore Studio. Install it once and Tab Solver finds it "
            "by itself.") in dialog
    assert "To choose a different location, use the desktop app." in dialog
    banner = _section(html, "external-banner")
    assert ">Load changes<" in banner and ">Done<" in banner and "Saved changes are waiting." in banner


def test_page_sends_the_musescore_commands():
    app = _text("app.js")
    for route in ('post("/api/external/start")', 'post("/api/external/load"', 'post("/api/external/end")'):
        assert route in app, route
    assert 'request("GET", "/api/external")' in _text("api.js")
    # The banner text, the state and whether MuseScore was found all come from the view.
    for word in ("external.message", "external.changed", "external.found", "external.download_url",
                 "external.done_label", "external.starting_message", "edits.locked", "edits.locked_reason",
                 "choose_musescore", '"pagehide"'):
        assert word in app, word
    assert "Done without loading" not in app  # the label comes from the view
    assert "MuseScore not found" in app


def _function(app: str, name: str) -> str:
    return re.search(rf"function {name}\([^)]*\) \{{(.*?)\n\}}", app, re.S).group(1)


def test_one_program_dialog_at_a_time():
    app = _text("app.js")
    assert "closeMuseScoreDialog" in _function(app, "openScannerDialog")
    assert "closeScannerDialog" in _function(app, "openMuseScoreDialog")


def test_corrections_are_locked_while_musescore_has_the_piece():
    app = _text("app.js")
    # The keyboard shortcuts and the correction commands check the lock.
    for name in ("onPopoverKey", "onHistoryKey", "correctNote", "correct", "stepHistory"):
        assert "locked" in _function(app, name).lower(), name
    sync = _function(app, "syncDisabled")
    assert "locked" in sync and "FIX_BUTTONS" in sync and "LOCKED_SELECTS" in sync
    assert re.search(r"const LOCKED_SELECTS = \[els\.clefSelect, els\.keySelect\]", app)
    assert "external-locked" in _text("index.html") or "edit-locked" in _text("index.html")


def test_the_start_shows_its_banner_at_once():
    app = _text("app.js")
    start = _function(app, "editInMuseScore")
    # The page's own in-flight state shows the banner; polling starts from the reply.
    assert "startExternalPolling" not in start and "externalStarting" in start


# --- two scanning programs, bars that do not add up ---

def test_page_sends_the_scan_engine_command():
    app = _text("app.js")
    assert re.search(r'post\("/api/scan-engine",\s*\{\s*engine:', app)
    assert "/api/scanner" not in app  # that name must stay unused (see server.py)
    assert re.search(r'scannerEngine\.addEventListener\("change",\s*changeScannerEngine\)', app)


def test_scanner_dialog_is_built_from_the_view():
    app = _text("app.js")
    fill = _function(app, "fillScannerDialog")
    assert "scanner.choices" in fill and "scanner.engine" in fill and "scanner.programs" in fill
    block = _function(app, "scannerProgram")
    for key in ("program.status", "program.location", "program.about", "program.link_label",
                "program.download_url", "program.found", "program.id"):
        assert key in block, key
    # No program is named in the page: both names come from the view.
    assert "Audiveris" not in fill + block and "homr" not in fill + block
    assert "choose_scanner(engine)" in _function(app, "chooseScanner")
    assert "chooseScanner(program.id)" in block
    html = _text("index.html")
    assert 'id="scanner-engine"' in html and 'id="scanner-programs"' in html
    assert "Get Audiveris" not in html  # the link's words come from the view too


def test_tab_marks_a_bar_that_does_not_add_up_from_the_view():
    draw = _function(_text("tabview.js"), "drawMeasureNumber")
    assert "bar_check" in draw and "is-uneven" in draw and "≠" in draw
    assert 'svg("title")' in draw  # the sentence is the tooltip
    assert ".tab-measure.is-uneven" in _text("style.css")


def test_problems_panel_does_not_contradict_a_hint():
    render = _function(_text("app.js"), "renderProblems")
    assert "score.hints.length" in render and "No fingering problems found." in render
    # The badge shows for hints alone too.
    hidden = re.search(r"flagsBadge\.hidden = ([^;]+);", render).group(1)
    assert "score.flags.length" in hidden and "score.hints.length" in hidden
