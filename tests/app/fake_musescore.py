"""A stand-in for MuseScore Studio used by the hand-off tests.

``python fake_musescore.py -o <dst> <src>`` converts, like ``MuseScore4.exe -o``:
- ``dst`` ending in ``.mscz``: writes a small zip holding the bytes of ``src`` (MusicXML)
  as ``score.musicxml``;
- ``dst`` ending in ``.musicxml`` with ``src`` such a zip: writes the stored bytes back out,
  so a test can "edit in MuseScore" by rewriting the zip's content;
- a ``src`` or ``dst`` stem containing ``fail``: exits 1 writing nothing;
- containing ``slow``: sleeps 30 s first (tests must stop it), then behaves normally;
- containing ``empty``: exits 0 writing an empty ``dst``.
Anything else it cannot do exits 2. ``--delay SECONDS`` before ``-o`` waits that long first
(tests use it to act while a conversion runs).

``python fake_musescore.py <file>`` (no ``-o``) is the "window": it sleeps until killed.
Tests must kill every window they start.
"""

import sys
import time
import zipfile
from pathlib import Path

INNER = "score.musicxml"


def write_mscz(path: Path, musicxml: bytes) -> None:
    """Write the fake ``.mscz``: a zip holding ``musicxml`` (tests use it to "edit" too)."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(INNER, musicxml)


def convert(src: Path, dst: Path) -> int:
    names = src.stem + " " + dst.stem
    if "fail" in names:
        return 1
    if "slow" in names:
        time.sleep(30)
    if "empty" in names:
        dst.write_bytes(b"")
        return 0
    if dst.suffix == ".mscz":
        write_mscz(dst, src.read_bytes())
        return 0
    if dst.suffix == ".musicxml" and zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            dst.write_bytes(z.read(INNER))
        return 0
    return 2


def main(argv: list[str]) -> int:
    if "--delay" in argv:
        i = argv.index("--delay")
        time.sleep(float(argv[i + 1]))
        argv = argv[:i] + argv[i + 2:]
    if "-o" in argv:
        i = argv.index("-o")
        dst = Path(argv[i + 1])
        src = Path([a for j, a in enumerate(argv) if j not in (i, i + 1)][0])
        return convert(src, dst)
    while True:  # the "window"
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
