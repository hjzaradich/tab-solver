"""The generator of the built app's third-party notices (packaging/third_party_notices.py)."""

import importlib.util
import platform
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "packaging" / "third_party_notices.py"


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location("tabsolver_third_party_notices", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def work(tmp_path):
    """A PyInstaller work folder whose build "contains" the standard library, this app and pytest."""
    folder = tmp_path / "work"
    folder.mkdir()
    modules = [("json", r"C:\py\Lib\json\__init__.py", "PYMODULE"),
               ("json.decoder", r"C:\py\Lib\json\decoder.py", "PYMODULE"),
               ("tabapp.session", r"C:\repo\src\tabapp\session.py", "PYMODULE"),
               ("_pytest.config", r"C:\py\Lib\site-packages\_pytest\config\__init__.py", "PYMODULE")]
    files = [("TabSolver.exe", r"C:\work\TabSolver.exe", "EXECUTABLE"),
             ("python312.dll", r"C:\py\python312.dll", "BINARY"),
             (r"tabapp\web\app.js", r"C:\repo\src\tabapp\web\app.js", "DATA")]
    (folder / "PYZ-00.toc").write_text(repr(("C:\\work\\PYZ-00.pyz", modules)), encoding="utf-8")
    (folder / "COLLECT-00.toc").write_text(repr((files, False, False, "TabSolver")), encoding="utf-8")
    return folder


def test_only_installed_packages_by_others_are_listed(tool, work):
    # json is the standard library, tabapp is this project (whether or not it is installed).
    assert tool.bundled_distributions(work) == ["pytest"]


def test_notices_text(tool, work):
    text = tool.notices(work)
    assert text.startswith("THIRD-PARTY NOTICES\n")
    assert "Tab Solver itself is under the MIT licence (see LICENSE.txt in this folder)." in text
    assert f"Python {platform.python_version()}\n" in text
    assert f"pytest {metadata.version('pytest')}\n" in text
    assert "Licence: MIT" in text and "Permission is hereby granted" in text  # pytest's own licence text
    assert "ships no licence file" not in text
    assert "PyInstaller bootloader" in text and "Microsoft components" in text
    # The programs the app only starts are named as NOT contained.
    assert "NOT contained: the scanning programs homr and Audiveris" in text
    assert text.endswith("\n") and "\r" not in text


def test_a_package_without_a_licence_file_says_so(tool, work, monkeypatch):
    monkeypatch.setattr(tool, "_licence_files", lambda name: [])
    assert "This package ships no licence file; the line above is what its metadata says." in tool.notices(work)


def test_command_line_writes_the_file(tool, work, tmp_path, capsys):
    out = tmp_path / "out" / "THIRD-PARTY-NOTICES.txt"
    out.parent.mkdir()
    assert tool.main([str(work), str(out)]) == 0
    assert out.read_text(encoding="utf-8") == tool.notices(work)
    assert "1 packages besides Python" in capsys.readouterr().out
    assert tool.main([]) == 2
    assert "WORK_FOLDER OUT_FILE" in capsys.readouterr().err


def test_the_build_ships_the_licence_and_the_notices():
    build = (ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8")
    assert "third_party_notices.py" in build and "THIRD-PARTY-NOTICES.txt" in build
    assert "LICENSE.txt" in build
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert licence.startswith("MIT License\n") and "Permission is hereby granted" in licence
