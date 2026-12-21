"""Draw the SGNL mark (clipped-corner badge + signal pulse) into installer/sgnl.ico. Standard library only."""
import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "installer" / "sgnl.ico"
BG, CYAN, MAG, WHITE = (5, 6, 13), (0, 240, 255), (255, 43, 214), (255, 255, 255)
FRAME = [(7, 1.5), (21, 1.5), (26.5, 7), (26.5, 21), (21, 26.5), (7, 26.5), (1.5, 21), (1.5, 7), (7, 1.5)]
PULSE = [(4.5, 15), (9, 15), (11, 8.5), (14, 20), (16.5, 11), (18.5, 15), (23.5, 15)]


def seg_dist(px, py, a, b):
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def inside(px, py, poly):
    c = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:]):
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            c = not c
    return c


def render(n):
    s = n / 28.0
    rows = []
    for y in range(n):
        row = bytearray([0])
        for x in range(n):
            px, py = (x + 0.5) / s, (y + 0.5) / s
            a, col = 0, BG
            if inside(px, py, FRAME):
                a, col = 255, BG
            glow = min(seg_dist(px, py, FRAME[i], FRAME[i + 1]) for i in range(len(FRAME) - 1))
            if glow < 1.1:
                a, col = 255, CYAN
            p = min(seg_dist(px, py, PULSE[i], PULSE[i + 1]) for i in range(len(PULSE) - 1))
            if p < 1.25:
                col = WHITE if p < 0.85 else tuple((w + m) // 2 for w, m in zip(WHITE, MAG))
            if math.hypot(px - 23.5, py - 15) < 2.0:
                col = MAG
            row += bytes(col) + bytes([a])
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main():
    sizes = [16, 32, 48, 256]
    pngs = [render(n) for n in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    ent = b""
    for n, p in zip(sizes, pngs):
        ent += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(p), off)
        off += len(p)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(head + ent + b"".join(pngs))
    print("wrote", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
