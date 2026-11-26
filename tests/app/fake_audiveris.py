"""A stand-in for Audiveris used by the scan tests: ``python fake_audiveris.py -output <dir> -- <input>``.

Other options Audiveris takes (``-batch``, ``-transcribe``, ``-export``,
``-constant KEY=VALUE``) are accepted and ignored, except that a ``-constant`` naming
``maxSlopeDiff`` marks the run as the second, "curved page" reading; ``-sheets N ...``
is read by the ``preview`` mode only. The input file is never read; its stem picks the
behaviour:
- contains ``previewcurved``: as ``preview`` below, but a curved-page reading of the
  picture itself with ``-sheets 1`` succeeds: it prints the two-sheet line and the
  scale, no clef warning, writes ``<dir>/<stem>.mxl`` and exits 0 (any other
  ``-sheets`` prints ``fake: no such sheet`` and exits 1);
- contains ``preview``: like the owner's phone photo with a hidden second picture.
  For an input that is not an ``.omr`` book it prints a two-sheet book whose sheet 2
  is "flagged as invalid" (with a small interline, three staves without a clef and a
  Java stack trace), writes ``<dir>/<stem>.omr`` and exits 1 with no ``.mxl``. For an
  ``.omr`` input with ``-sheets 1`` it prints an "exported to" line, writes
  ``<dir>/<stem>.mxl`` and exits 0; with any other ``-sheets`` it prints
  ``fake: no such sheet`` and exits 1;
- contains ``curved`` (without ``preview``): a page whose staves bend. A normal reading
  prints two "no recognized header clef" warnings and writes ``<dir>/<stem>/<stem>.mxl``;
  a curved-page reading prints none and writes the same file, except that
  ``curvedsame`` prints the two warnings again and ``curvedbroken`` exits 1 writing nothing;
- contains ``lost``: prints an "Error visiting Measure{#5}" warning, then behaves normally;
- contains ``nostaff``: prints "No regularly spaced lines found" with a stack trace,
  exits 1 and writes nothing (no ``.omr`` either);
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

# Lines in the shape real Audiveris 5.11 printed for the owner's phone photo.
STACK = [
    "java.lang.Exception: Error in reaching step PAGE",
    "\tat org.audiveris.omr.sheet.BasicBook.reachBookStep(BasicBook.java:1700)",
    "\tat org.audiveris.omr.CLI$ProcessBook.processBook(CLI.java:500)",
]


def write_mxl(path: Path) -> None:
    """Write a compressed MusicXML file holding the study, as Audiveris would."""
    path.parent.mkdir(parents=True, exist_ok=True)
    inner = path.stem + ".xml"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml",
                   f'<container><rootfiles><rootfile full-path="{inner}"/></rootfiles></container>')
        z.writestr(inner, STUDY.read_bytes())


def sheets(argv: list[str]) -> list[str]:
    """The values after ``-sheets``, up to the next option."""
    if "-sheets" not in argv:
        return []
    values = []
    for arg in argv[argv.index("-sheets") + 1:]:
        if arg.startswith("-"):
            break
        values.append(arg)
    return values


def curved_reading(argv: list[str]) -> bool:
    """Whether this run is the second, "curved page" reading."""
    return any("maxSlopeDiff" in arg for arg in argv)


def clef_warnings(count: int) -> None:
    for n in range(1, count + 1):
        print(f"WARN  [x#1]  ClefBuilder 300  | Staff#{n} no recognized header clef.", flush=True)


def preview(argv: list[str], src: Path, out_dir: Path) -> int:
    """The ``preview`` and ``previewcurved`` modes (see the module docstring)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if src.suffix != ".omr" and "curved" in src.stem and curved_reading(argv):
        if sheets(argv) != ["1"]:
            print("fake: no such sheet", flush=True)
            return 1
        print(f"INFO  [x]  Book 560  | 2 sheets in {src}", flush=True)
        print("INFO  [x#1]  ScaleBuilder 230  | Scale{ interline(10,11,12) line(1,2,4) beam(9)}", flush=True)
        write_mxl(out_dir / f"{src.stem}.mxl")
        return 0
    if src.suffix == ".omr":
        if sheets(argv) != ["1"]:
            print("fake: no such sheet", flush=True)
            return 1
        target = out_dir / f"{src.stem}.mxl"
        write_mxl(target)
        print(f"INFO  [{src.stem}]  ScoreExporter 164  | Score {src.stem} exported to {target}", flush=True)
        return 0
    print(f"INFO  [x]  Book 560  | 2 sheets in {src}", flush=True)
    print("INFO  [x#1]  ScaleBuilder 230  | Scale{ interline(10,11,12) line(1,2,4) beam(9)}", flush=True)
    clef_warnings(3)
    print("WARN  [x#2]  SheetStub 700  | Sheet x#2 flagged as invalid.", flush=True)
    for line in STACK:
        print(line, flush=True)
    (out_dir / f"{src.stem}.omr").write_bytes(b"book")
    return 1


def main(argv: list[str]) -> int:
    out_dir = Path(argv[argv.index("-output") + 1])
    src = Path(argv[argv.index("--") + 1])
    stem = src.stem
    print("fake: start", flush=True)
    code = 0
    if "preview" in stem:
        code = preview(argv, src, out_dir)
    elif "curved" in stem:
        again = curved_reading(argv)
        if not again or "same" in stem:
            clef_warnings(2)
        if again and "broken" in stem:
            code = 1
        else:
            write_mxl(out_dir / stem / f"{stem}.mxl")
    elif "nostaff" in stem:
        print("WARN  [x]  StepException 40  | StepException: No regularly spaced lines found", flush=True)
        for line in STACK:
            print(line, flush=True)
        code = 1
    elif "fail" in stem:
        code = 1
    elif "empty" in stem:
        pass
    else:
        if "slow" in stem:
            time.sleep(30)
        if "lost" in stem:
            print("WARN  [x]  PartwiseBuilder 2229 | Error visiting Measure{#5} in {Page#1.1}", flush=True)
        if "two" in stem:
            for n in (1, 2):
                write_mxl(out_dir / stem / f"{stem}.mvt{n}.mxl")
        else:
            write_mxl(out_dir / stem / f"{stem}.mxl")
    print("fake: done", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
