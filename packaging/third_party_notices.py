"""Write the third-party notices of a built app: the software by others it contains, with licences.

    python packaging/third_party_notices.py WORK_FOLDER OUT_FILE

``WORK_FOLDER`` is PyInstaller's work folder for the app (it holds ``PYZ-00.toc`` and
``COLLECT-00.toc``, the lists of everything that went into the build); ``OUT_FILE`` is the
text file to write, normally ``dist/TabSolver/THIRD-PARTY-NOTICES.txt``. ``build.ps1`` runs
this after every build, so the notices always describe that build.

WHY generated and not written by hand: the licences of the packages inside the app (MIT,
BSD, PSF) ask that their notice travels with every copy, and which packages and versions
are inside changes whenever a dependency is updated. Standard library only.
"""

from __future__ import annotations

import ast
import platform
import sys
from importlib import metadata
from pathlib import Path, PurePosixPath

# This project's own distribution name (normalised): it is not "third-party".
_OWN = "tab-solver"
_LICENCE_NAMES = ("licen", "copying", "notice", "authors")
_RULE = "=" * 78

_INTRO = """\
THIRD-PARTY NOTICES

Tab Solver itself is under the MIT licence (see LICENSE.txt in this folder).
This build of Tab Solver also contains the software listed below, written by
others. Each is used under its own licence, reproduced here.

NOT contained: the scanning programs homr and Audiveris and the notation
program MuseScore Studio. Tab Solver only starts them when they are installed
on the computer; they are separate programs with their own licences.
"""

_OTHER = """\
PyInstaller bootloader
----------------------
The program file (TabSolver.exe) starts with PyInstaller's bootloader.
PyInstaller is licensed under the GPL 2.0 or later, with a special exception
that allows apps built with it to be distributed under any licence.
https://pyinstaller.org/en/stable/license.html

Microsoft components
--------------------
The Microsoft Visual C++ runtime files (VCRUNTIME140*.dll) come with Python
for Windows and are covered in Python's licence text above. The WebView2 SDK
files (Microsoft.Web.WebView2.*.dll) come inside pywebview; they are
copyright Microsoft Corporation, and their licence is on the package's page:
https://www.nuget.org/packages/Microsoft.Web.WebView2
"""


def _toc_entries(path: Path) -> list[tuple]:
    """The (name, source path, kind) entries of a PyInstaller ``.toc`` file, wherever its list sits."""
    data = ast.literal_eval(path.read_text(encoding="utf-8"))
    parts = data if isinstance(data, tuple) else (data,)
    return [entry for part in parts if isinstance(part, list) for entry in part
            if isinstance(entry, tuple) and entry and isinstance(entry[0], str)]


def _normalised(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def bundled_distributions(work: Path) -> list[str]:
    """The names of the installed packages (distributions) that went into the build in ``work``.

    Read from the top-level module and file names in ``PYZ-00.toc`` and ``COLLECT-00.toc``;
    standard-library modules belong to no distribution and drop out. This project's own
    package is left out. Sorted without regard to case.
    """
    tops: set[str] = set()
    for toc in ("PYZ-00.toc", "COLLECT-00.toc"):
        for entry in _toc_entries(Path(work) / toc):
            first = entry[0].replace("\\", "/").split("/")[0]
            tops.add(first.split(".")[0])
    owners = metadata.packages_distributions()
    names = {dist for top in tops for dist in owners.get(top, ())}
    return sorted((n for n in names if _normalised(n) != _OWN), key=str.lower)


def _licence_name(meta) -> str:
    """What the package's metadata calls its licence, in one line."""
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    declared = (meta.get("License") or "").strip().splitlines()
    if declared and len(declared[0]) < 60:
        return declared[0]
    named = [c.rsplit("::", 1)[-1].strip() for c in meta.get_all("Classifier", [])
             if c.startswith("License ::")]
    return ", ".join(named) or "see the text below"


def _home_page(meta) -> str | None:
    if meta.get("Home-page"):
        return meta["Home-page"]
    urls = [u.split(",", 1)[-1].strip() for u in meta.get_all("Project-URL", [])]
    return urls[0] if urls else None


def _licence_files(name: str) -> list[tuple[str, str]]:
    """(path inside the install, text) of every licence-like file ``name`` ships in a ``.dist-info`` folder.

    That covers the package's own files and those of packages it carries inside itself
    (setuptools does).
    """
    found = []
    for file in metadata.files(name) or []:
        parts = PurePosixPath(str(file).replace("\\", "/")).parts
        if not any(part.endswith(".dist-info") for part in parts[:-1]):
            continue
        if not parts[-1].lower().startswith(_LICENCE_NAMES):
            continue
        try:
            text = Path(file.locate()).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found.append(("/".join(parts), text.strip()))
    return found


def _section(name: str) -> str:
    """The notice of one distribution: name, version, licence, home page, licence texts."""
    meta = metadata.metadata(name)
    title = f"{meta['Name']} {metadata.version(name)}"
    lines = [title, "-" * len(title), f"Licence: {_licence_name(meta)}"]
    if _home_page(meta):
        lines.append(_home_page(meta))
    files = _licence_files(name)
    if not files:
        lines += ["", "This package ships no licence file; the line above is what its metadata says."]
    for path, text in files:
        lines += ["", f"[{path}]", "", text]
    return "\n".join(lines)


def _python_section() -> str:
    title = f"Python {platform.python_version()}"
    lines = [title, "-" * len(title), "Licence: PSF-2.0 (Python Software Foundation License)",
             "https://www.python.org/", ""]
    licence = Path(sys.base_prefix) / "LICENSE.txt"
    try:
        lines.append(licence.read_text(encoding="utf-8", errors="replace").strip())
    except OSError:
        lines.append("The licence text is at https://docs.python.org/3/license.html")
    return "\n".join(lines)


def notices(work: Path) -> str:
    """The whole notices text for the build whose PyInstaller work folder is ``work``."""
    sections = [_INTRO, _python_section()]
    sections += [_section(name) for name in bundled_distributions(work)]
    sections.append(_OTHER)
    return f"\n\n{_RULE}\n\n".join(section.strip("\n") for section in sections) + "\n"


def main(argv: list[str]) -> int:
    """Command line: ``WORK_FOLDER OUT_FILE``; returns the exit code."""
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    work, out = Path(argv[0]), Path(argv[1])
    out.write_text(notices(work), encoding="utf-8", newline="\n")
    print(f"wrote {out} ({len(bundled_distributions(work))} packages besides Python)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
