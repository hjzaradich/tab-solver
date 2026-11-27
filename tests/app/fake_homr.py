"""A stand-in for homr used by the scan tests: ``python fake_homr.py --mode <name> [--no-title] <image>``.

Like the real program it writes its result NEXT TO the image, as ``<stem>.musicxml``, plus a
``<stem>_teaser.png`` picture. The image is never read; ``<name>`` picks the behaviour (the
session copies every page to ``input<suffix>``, so the image's own name says nothing):
- contains ``nohomr``: prints homr's "No noteheads or clefs found" error, exits 1, writes nothing;
- contains ``homrslow``: sleeps 30 s first (tests must stop it), then behaves normally;
- otherwise: prints the lines real homr 0.7.1 prints for a page with two rows of music and
  writes the two files.
It always prints ``fake homr: start`` first and ``fake homr: done`` last. The result is a
copy of ``tests/fixtures/study.musicxml``.
"""

import sys
import time
from pathlib import Path

STUDY = Path(__file__).parents[1] / "fixtures" / "study.musicxml"


def main(argv: list[str]) -> int:
    mode = argv[argv.index("--mode") + 1]
    image = Path(argv[-1])
    print("fake homr: start", flush=True)
    print(f"Processing {image}", flush=True)
    code = 0
    if "nohomr" in mode:
        print("Found 0 staff line fragments", flush=True)
        print("Found 0 noteheads", flush=True)
        print(f"An error occurred while processing {image}: No noteheads or clefs found", flush=True)
        code = 1
    else:
        if "homrslow" in mode:
            time.sleep(30)
        print("Starting Inference.", flush=True)
        print("Found 2 staffs", flush=True)
        for row in range(2):
            print(f"Dewarping staff {row}", flush=True)
            print(f"Running TrOmr inference on staff image {row}", flush=True)
        target = image.with_suffix(".musicxml")
        target.write_bytes(STUDY.read_bytes())
        image.with_name(image.stem + "_teaser.png").write_bytes(b"picture")
        print(f"Result was written to {target}", flush=True)
    print("fake homr: done", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
