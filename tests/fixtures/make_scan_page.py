"""How ``scan_page.png`` was made: one treble staff, two 4/4 bars of quarter notes.

The notes are C5 D5 E5 F5 | G4 A4 B4 C5. This script documents the fixture and is
never run by the tests (pytest does not collect it: its name does not start with
``test_``). Re-running it needs Pillow and the Windows fonts ``seguisym.ttf`` and
``timesbd.ttf``: ``python tests/fixtures/make_scan_page.py tests/fixtures/scan_page.png``.
"""
import sys

from PIL import Image, ImageDraw, ImageFont

IL = 24                     # interline, px
W, H = 2000, 700
y0 = 300                    # top staff line
STEP = {"F5": 0, "E5": 1, "D5": 2, "C5": 3, "B4": 4, "A4": 5, "G4": 6, "F4": 7, "E4": 8}


def main(out: str) -> None:
    """Draw the page and save it to ``out`` at 300 dpi."""
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    x_left, x_right = 150, 1850
    for i in range(5):
        y = y0 + i * IL
        d.rectangle([x_left, y - 1, x_right, y + 1], fill=0)

    # clef
    sym = ImageFont.truetype(r"C:\Windows\Fonts\seguisym.ttf", 172)
    bb = sym.getbbox("\U0001D11E")
    glyph_h = bb[3] - bb[1]
    top = (y0 + 3 * IL) - int(0.635 * glyph_h)
    d.text((x_left + 20 - bb[0], top - bb[1]), "\U0001D11E", font=sym, fill=0)

    # time signature 4/4
    tf = ImageFont.truetype(r"C:\Windows\Fonts\timesbd.ttf", 74)
    for yy in (y0, y0 + 2 * IL):
        b = tf.getbbox("4")
        d.text((x_left + 150 - b[0], yy + (2 * IL - (b[3] - b[1])) // 2 - b[1]), "4", font=tf, fill=0)

    def head(x, name):
        y = y0 + STEP[name] * IL // 2
        w, h = int(IL * 1.25), int(IL * 0.92)
        tile = Image.new("L", (w * 4, h * 4), 0)
        ImageDraw.Draw(tile).ellipse([0, 0, w * 4 - 1, h * 4 - 1], fill=255)
        tile = tile.rotate(22, expand=True, resample=Image.BICUBIC).resize(
            (int(w * 1.08), int(h * 1.22)), Image.LANCZOS)
        img.paste(0, (x - tile.width // 2, y - tile.height // 2), tile)
        up = STEP[name] >= 4                     # B4 and below: stem up
        if up:
            sx = x + tile.width // 2 - 3
            d.rectangle([sx, y - int(3.5 * IL), sx + 2, y - 4], fill=0)
        else:
            sx = x - tile.width // 2 + 1
            d.rectangle([sx, y + 4, sx + 2, y + int(3.5 * IL)], fill=0)

    notes = ["C5", "D5", "E5", "F5", "G4", "A4", "B4", "C5"]
    xs = [460 + i * 150 for i in range(4)] + [1160 + i * 150 for i in range(4)]
    for x, n in zip(xs, notes):
        head(x, n)
    # barlines
    d.rectangle([1040, y0, 1042, y0 + 4 * IL], fill=0)
    d.rectangle([x_right - 22, y0, x_right - 20, y0 + 4 * IL], fill=0)
    d.rectangle([x_right - 10, y0, x_right, y0 + 4 * IL], fill=0)
    img.save(out, dpi=(300, 300))


if __name__ == "__main__":
    main(sys.argv[1])
