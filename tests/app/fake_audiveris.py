"""A stand-in for Audiveris used by the scan tests: ``python fake_audiveris.py -output <dir> -- <input>``.

The input file is never read; its stem picks the behaviour:
- contains ``fail``: exits 1 and writes nothing;
- contains ``empty``: exits 0 and writes nothing;
- contains ``slow``: sleeps 30 s first (tests must stop it), then behaves normally;
- contains ``two``: writes ``<dir>/<stem>/<stem>.mvt1.mxl`` and ``.mvt2.mxl``;
- otherwise: writes ``<dir>/<stem>/<stem>.mxl``.
It always prints ``fake: start`` first and ``fake: done`` last. Every ``.mxl`` is a zip
of ``tests/fixtures/study.musicxml`` with a ``META-INF/container.xml``.
"""

import sys
import time
import zipfile
from pathlib import Path

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"


def write_mxl(path: Path) -> None:
    """Write a compressed MusicXML file holding the study, as Audiveris would."""
    path.parent.mkdir(parents=True, exist_ok=True)
    inner = path.stem + ".xml"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml",
                   f'<container><rootfiles><rootfile full-path="{inner}"/></rootfiles></container>')
        z.writestr(inner, STUDY.read_bytes())


def main(argv: list[str]) -> int:
    out_dir = Path(argv[argv.index("-output") + 1])
    stem = Path(argv[argv.index("--") + 1]).stem
    print("fake: start", flush=True)
    code = 0
    if "fail" in stem:
        code = 1
    elif "empty" in stem:
        pass
    else:
        if "slow" in stem:
            time.sleep(30)
        if "two" in stem:
            for n in (1, 2):
                write_mxl(out_dir / stem / f"{stem}.mvt{n}.mxl")
        else:
            write_mxl(out_dir / stem / f"{stem}.mxl")
    print("fake: done", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
