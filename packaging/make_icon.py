"""Writes ``icon.ico``: a dark rounded square with staff lines and a filled note head.

Standard library only (``struct``, ``zlib``), deterministic: running it twice gives
byte-identical files. Small sizes draw fewer, thicker lines because six thin lines
would blur into grey at 16 px.

Run:  python packaging/make_icon.py
"""

import struct
import zlib
from pathlib import Path

SIZES = (16, 32, 48, 256)
LINES = {16: 3, 32: 4, 48: 6, 256: 6}  # staff lines per size
SUPERSAMPLE = 4  # sub-pixels per side, for smooth edges
BACKGROUND = (30, 41, 59)
LINE = (226, 232, 240)
DOT = (251, 191, 36)


def _shape_at(size: int, u: float, v: float) -> str | None:
    """Which part of the mark covers the unit-square point (u, v): 'dot', 'line', 'bg' or None."""
    radius = 0.2
    # Rounded-square outline of the whole icon.
    cx, cy = min(max(u, radius), 1 - radius), min(max(v, radius), 1 - radius)
    if (u - cx) ** 2 + (v - cy) ** 2 > radius ** 2:
        return None
    n = LINES[size]
    top, bottom = 0.24, 0.76
    thick = max(1.5 / size, 0.04 if n > 3 else 0.075)  # at least ~1.5 px
    dot_u, dot_v = 0.62, top + (bottom - top) * (n - 2) / (n - 1)  # sits on the 2nd line from the bottom
    dot_r = 0.14 if size <= 16 else 0.11
    if (u - dot_u) ** 2 + (v - dot_v) ** 2 <= dot_r ** 2:
        return "dot"
    if 0.12 <= u <= 0.88:
        for i in range(n):
            if abs(v - (top + (bottom - top) * i / (n - 1))) <= thick / 2:
                return "line"
    return "bg"


def _pixels(size: int) -> bytes:
    """RGBA rows (with PNG filter byte 0) for one icon size."""
    colors = {"bg": BACKGROUND, "line": LINE, "dot": DOT}
    ss = SUPERSAMPLE
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            total = [0, 0, 0]
            covered = 0
            for sy in range(ss):
                for sx in range(ss):
                    part = _shape_at(size, (x + (sx + 0.5) / ss) / size, (y + (sy + 0.5) / ss) / size)
                    if part is not None:
                        covered += 1
                        for k, c in enumerate(colors[part]):
                            total[k] += c
            if covered:
                rows.extend(t // covered for t in total)
            else:
                rows.extend((0, 0, 0))
            rows.append(255 * covered // (ss * ss))
    return bytes(rows)


def _chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def png(size: int) -> bytes:
    """One icon size as a PNG file."""
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(_pixels(size), 9)) + _chunk(b"IEND", b""))


def ico() -> bytes:
    """All sizes packed into an ICO file of PNG-encoded images."""
    images = [png(s) for s in SIZES]
    out = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, data in zip(SIZES, images):
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return bytes(out) + b"".join(images)


if __name__ == "__main__":
    target = Path(__file__).with_name("icon.ico")
    target.write_bytes(ico())
    print(f"wrote {target} ({target.stat().st_size} bytes)")
