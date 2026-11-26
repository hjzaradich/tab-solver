"""Static checks on the page files in ``web_dir()``: present, wired up, self-contained, safe."""

import re
import shutil
import subprocess

import pytest

from tabapp.resources import web_dir

PAGE_FILES = ("index.html", "style.css", "api.js", "tabview.js", "app.js")
REQUIRED_IDS = ("open-button", "sample-button", "export-menu", "instrument-form", "tab", "flags",
                "status", "scan-overlay", "note-popover", "original-panel")
JS_FILES = ("api.js", "tabview.js", "app.js")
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
