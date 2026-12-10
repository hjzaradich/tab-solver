"""The documentation stays true to the code: files present, links and paths real, API complete.

Fast and offline: no server or window is started. ``Session()`` is constructed (with its data
and temp folders inside ``tmp_path``) only to read the real keys of the view.
"""

import argparse
import importlib.util
import re
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

DOCS = (
    "README.md",
    "CLAUDE.md",
    "docs/ARCHITECTURE.md",
    "docs/SOLVER.md",
    "docs/API.md",
    "docs/DEVELOPMENT.md",
    "docs/TROUBLESHOOTING.md",
    "docs/DECISIONS.md",
    "docs/OPEN-ITEMS.md",
    "docs/superpowers/README.md",
)
# Documents whose fenced command lines must name real commands.
COMMAND_DOCS = ("README.md", "docs/DEVELOPMENT.md")

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
BACKTICK_PATH = re.compile(r"`((?:src|tests|docs|packaging)[/\\][^`\s]*)`")
FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.M | re.S)
PYTHON_M = re.compile(r"\bpython -m ([\w.]+)")
# Leading environment settings: `PYTHONPATH=src ` (bash) or `$env:PYTHONPATH = "src"; ` (PowerShell).
ENV_PREFIX = re.compile(r"^(?:\w+=\S+\s+|\$env:\w+\s*=\s*\"[^\"]*\";\s*)+")
OPTION = re.compile(r"(?<![\w-])(--[a-z][\w-]*)")


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _outside_fences(text: str) -> str:
    return FENCE.sub("", text)


def _fenced_lines(text: str) -> list[str]:
    return [line.strip() for block in FENCE.findall(text) for line in block.splitlines() if line.strip()]


@pytest.mark.parametrize("name", DOCS)
def test_document_exists_and_is_not_empty(name):
    path = ROOT / name
    assert path.is_file(), name
    assert path.read_text(encoding="utf-8").strip(), name


@pytest.mark.parametrize("name", DOCS)
def test_relative_links_resolve(name):
    base = (ROOT / name).parent
    for target in LINK.findall(_outside_fences(_read(name))):
        if re.match(r"[a-z]+:", target) or target.startswith("#"):
            continue  # web links and same-page anchors
        path = target.split("#", 1)[0]
        assert (base / path).exists(), f"{name}: broken link {target}"


@pytest.mark.parametrize("name", DOCS)
def test_backticked_repo_paths_exist(name):
    for raw in BACKTICK_PATH.findall(_read(name)):
        path = raw.replace("\\", "/").split("::", 1)[0].rstrip("/")
        if "*" in path:
            assert list(ROOT.glob(path)), f"{name}: nothing matches `{raw}`"
        else:
            assert (ROOT / path).exists(), f"{name}: no such path `{raw}`"


def _view_keys(value, prefix: str = "") -> set[str]:
    """Dotted key paths of a JSON value: ``a.b`` for objects, ``a[].b`` for lists of objects."""
    keys: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            path = f"{prefix}.{k}" if prefix else k
            keys.add(path)
            keys |= _view_keys(v, path)
    elif isinstance(value, list):
        for item in value:
            keys |= _view_keys(item, prefix + "[]")
    return keys


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Keep a Session's settings, logs and work folder inside tmp_path."""
    monkeypatch.setenv("TABSOLVER_HOME", str(tmp_path / "home"))
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))


def test_api_doc_names_every_route_and_view_key(isolated):
    from tabapp.server import ROUTES
    from tabapp.session import Session

    api = _read("docs/API.md")
    for method, path in ROUTES:
        assert f"{method} {path}" in api, f"docs/API.md does not document {method} {path}"

    session = Session()
    try:
        keys = _view_keys(session.view()) | _view_keys(session.open_sample())
    finally:
        session.close()
    missing = sorted(k for k in keys if f"`{k}`" not in api)
    assert not missing, f"docs/API.md does not list these view keys: {missing}"


def _scripts() -> set[str]:
    """Command names from [project.scripts] and [project.gui-scripts] in pyproject.toml."""
    names, section = set(), ""
    for line in _read("pyproject.toml").splitlines():
        if line.startswith("["):
            section = line.strip()
        elif section in ("[project.scripts]", "[project.gui-scripts]") and "=" in line:
            names.add(line.split("=", 1)[0].strip())
    return names


def _parser_of(parse, monkeypatch, argv) -> argparse.ArgumentParser:
    """The ArgumentParser that ``parse(argv)`` builds and uses."""
    seen = []
    original = argparse.ArgumentParser.parse_args

    def spy(self, *args, **kwargs):
        seen.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", spy)
    parse(argv)
    monkeypatch.undo()
    return seen[0]


def _options(parser: argparse.ArgumentParser) -> set[str]:
    return {s for a in parser._actions for s in a.option_strings if s.startswith("--")} - {"--help"}


@pytest.fixture
def real_options(monkeypatch):
    """Long options of ``python -m tabapp`` and of ``tab-solver``, read from their parsers."""
    from tabapp.__main__ import parse_args
    from tabsolver import cli, compare

    app = _options(_parser_of(parse_args, monkeypatch, []))
    solver = _options(cli._parser())
    return {"tabapp": app, "tabsolver.cli": solver, "tab-solver": solver,
            "tabsolver.compare": _options(compare._parser())}


@pytest.mark.parametrize("name", COMMAND_DOCS)
def test_fenced_commands_exist_and_use_real_options(name, real_options):
    scripts = _scripts()
    for line in _fenced_lines(_read(name)):
        command = ENV_PREFIX.sub("", line)
        program = None
        for module in PYTHON_M.findall(command):
            assert importlib.util.find_spec(module) is not None, f"{name}: no module {module!r}: {line}"
            program = module
        if command.startswith("tab-solver"):
            first = command.split()[0]
            assert first in scripts, f"{name}: {first!r} is not a script in pyproject.toml: {line}"
            program = first
        if program in real_options:
            for option in OPTION.findall(command):
                assert option in real_options[program], f"{name}: {program} has no {option}: {line}"


def test_tabapp_option_table_matches_parse_args(real_options):
    """docs/DEVELOPMENT.md has a section headed "python -m tabapp options" listing every option."""
    text = _read("docs/DEVELOPMENT.md")
    match = re.search(r"^#+ [^\n]*python -m tabapp[^\n]* options[^\n]*$(.*?)(?=^#)", text, re.M | re.S)
    assert match, "docs/DEVELOPMENT.md needs a section headed '... `python -m tabapp` options'"
    listed = set(OPTION.findall(match.group(1)))
    assert listed == real_options["tabapp"]
    assert "`FILE`" in match.group(1), "the optional FILE argument is not listed"


_VIEW_ROOTS = ("app", "document", "instrument", "presets", "score", "pins", "notices", "scan", "scanner",
               "display", "edits", "focus_note", "external")
# First cell of a table row: a backticked key such as `score.moments[].notes[].id`.
_ROW_KEY = re.compile(r"^\| `([a-z_]+(?:\[\])?(?:\.[a-z_]+(?:\[\])?)*)` \|", re.M)


def test_api_doc_view_rows_exist_in_the_real_view(isolated):
    """Every key API.md's view tables list is in a real view (catches stale rows)."""
    from tabapp.session import Session

    session = Session()
    try:
        session.open_sample()
        session.pin(0, 2, 5)  # so "pins" has an entry
        keys = _view_keys(session.view())
    finally:
        session.close()
    documented = {k for k in _ROW_KEY.findall(_read("docs/API.md"))
                  if k.split(".", 1)[0].removesuffix("[]") in _VIEW_ROOTS}
    assert len(documented) > 50, "the view tables were not found; has their format changed?"
    stale = sorted(documented - keys)
    assert not stale, f"docs/API.md lists keys the view does not have: {stale}"


def test_claude_md_is_short():
    assert len(_read("CLAUDE.md").splitlines()) < 60
