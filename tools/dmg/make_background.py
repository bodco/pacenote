#!/usr/bin/env python3
"""PB-244: draws the disk image background (background.png at 72 dpi, background@2x.png at 144 dpi) in the Roadbook
light colours: a yellow header band with the instruction in English and Ukrainian, and an arrow from Pacenote to
Applications. Standard library only (a 5x7 pixel font for the few letters used, PNG written with zlib), so it runs
anywhere and gives the same bytes every time. The PNGs are committed; run this when the text or the layout changes:

    python3 tools/dmg/make_background.py

The layout numbers come from tools/make_dmg.py, the one source (the Finder icon positions use the same ones).
"""
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import make_dmg as md  # noqa: E402

PAPER = (0xF3, 0xEF, 0xE4)      # Roadbook light: bg, ink, ink2, rule, accent (design/themes/_themes.js, rbL)
INK = (0x14, 0x12, 0x0E)
RULE = (0xD3, 0xCB, 0xB8)
ACCENT = (0xFF, 0xD6, 0x0A)

GLYPHS = {
    " ": ["00000"] * 7,
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01111"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "N": ["10001", "11001", "10101", "10101", "10011", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    # Cyrillic letters whose shape is not a Latin one (E, P, T, I, B, A, C, O, H look the same and share a key)
    "П": ["11111", "10001", "10001", "10001", "10001", "10001", "10001"],   # Pe
    "Г": ["11111", "10000", "10000", "10000", "10000", "10000", "10000"],   # Ge
    "Я": ["01111", "10001", "10001", "01111", "00101", "01001", "10001"],   # Ya
    "Ь": ["10000", "10000", "10000", "11110", "10001", "10001", "11110"],   # soft sign
    "Н": None,                                                               # Cyrillic En = Latin H
    "Е": None, "Р": None, "Т": None, "І": None, "В": None,
}
ALIAS = {"Н": "H", "Е": "E", "Р": "P", "Т": "T", "І": "I", "В": "B"}


class Canvas:
    def __init__(self, w, h, color):
        self.w, self.h = w, h
        self.rows = [bytearray(bytes(color) * w) for _ in range(h)]

    def rect(self, x0, y0, x1, y1, color):
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(self.w, int(x1)), min(self.h, int(y1))
        for y in range(y0, y1):
            self.rows[y][x0 * 3:x1 * 3] = bytes(color) * (x1 - x0)

    def triangle_right(self, x_base, y_mid, half, length, color):
        """An arrow head pointing right: its flat side at x_base, its tip at x_base + length."""
        for dy in range(-half, half + 1):
            span = int(length * (1 - abs(dy) / float(half + 1)))
            self.rect(x_base, y_mid + dy, x_base + span, y_mid + dy + 1, color)

    def text_width(self, text, px):
        return len(text) * 6 * px - px

    def text(self, x, y, text, px, color):
        for ch in text:
            g = GLYPHS.get(ALIAS.get(ch, ch)) or GLYPHS[ALIAS[ch]]
            for ry, row in enumerate(g):
                for rx, bit in enumerate(row):
                    if bit == "1":
                        self.rect(x + rx * px, y + ry * px, x + (rx + 1) * px, y + (ry + 1) * px, color)
            x += 6 * px

    def png(self, dpi):
        def chunk(tag, data):
            body = tag + data
            return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        raw = b"".join(b"\x00" + bytes(r) for r in self.rows)
        ppm = int(round(dpi / 0.0254))
        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                + chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
                + chunk(b"IDAT", zlib.compress(raw, 9))
                + chunk(b"IEND", b""))


def draw(scale):
    w, h = md.WINDOW_SIZE
    s = scale
    c = Canvas(w * s, h * s, PAPER)
    c.rect(0, 0, w * s, 92 * s, ACCENT)                 # header band, square corners (Roadbook)
    c.rect(0, 92 * s, w * s, 95 * s, INK)
    for text, px, y in ((md.LINE_EN.upper(), 3, 18), (md.LINE_UK.upper(), 2, 58)):
        tw = c.text_width(text, px * s)
        c.text((w * s - tw) // 2, y * s, text, px * s, INK)
    half_icon = md.ICON_SIZE // 2
    x0 = md.APP_CENTER[0] + half_icon + 34
    x1 = md.APPLICATIONS_CENTER[0] - half_icon - 34
    y = md.APP_CENTER[1]
    c.rect(x0 * s, (y - 4) * s, (x1 - 26) * s, (y + 4) * s, INK)    # shaft
    c.triangle_right((x1 - 28) * s, y * s, 20 * s, 28 * s, INK)      # head
    c.rect(60 * s, 296 * s, (w - 60) * s, 297 * s, RULE)            # a thin rule above the Read me first icon
    return c


def main():
    for scale, name, dpi in ((1, "background.png", 72), (2, "background@2x.png", 144)):
        data = draw(scale).png(dpi)
        with open(os.path.join(HERE, name), "wb") as f:
            f.write(data)
        print("wrote %s (%d bytes)" % (name, len(data)))


if __name__ == "__main__":
    main()
