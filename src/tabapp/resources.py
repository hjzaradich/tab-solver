"""Locations of the files shipped inside the package (page and sample score).

Resolved from this file so it also works in a PyInstaller build that collects
the data folders under ``tabapp/``.
"""

from pathlib import Path

_ROOT = Path(__file__).resolve().parent


def web_dir() -> Path:
    """Folder holding the page served to the window."""
    return _ROOT / "web"


def sample_path() -> Path:
    """The bundled sample score."""
    return _ROOT / "samples" / "study.musicxml"
