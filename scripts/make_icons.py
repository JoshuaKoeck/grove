"""The app icons (PNG) from favicon.svg's pixel grid: grove's mark on its dark square.

Browsers want PNGs to install grove as an app (192 and 512 px; 180 px for Apple). The mark sits in
the middle 60% of a full square, so the icon also works where it's cut to a circle ("maskable").
Run from the repository: python scripts/make_icons.py
"""

import re
import struct
import zlib
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "src" / "grove" / "web" / "static"
BG, FG = (0x0D, 0x10, 0x17), (0x5B, 0xD6, 0x9A)


def mark() -> set[tuple[int, int]]:
    """The mark's 20x20 cells, from the path in favicon.svg (rows of "MxYh..v1h-..z")."""
    d = re.search(r'fill="#5BD69A"[^>]* d="([^"]+)"', (STATIC / "favicon.svg").read_text())[1]
    cells = set()
    for x, y, w in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\d+z", d):
        cells.update((int(x) + i, int(y)) for i in range(int(w)))
    return cells


def png(size: int, cells: set[tuple[int, int]]) -> bytes:
    cell = int(size * 0.6) // 20
    off = (size - cell * 20) // 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            cx, cy = (x - off) // cell, (y - off) // cell
            row += bytes(FG if x >= off and y >= off and (cx, cy) in cells else BG)
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    cells = mark()
    assert len(cells) > 100, "couldn't read the mark from favicon.svg"
    for size in (180, 192, 512):
        (STATIC / f"icon-{size}.png").write_bytes(png(size, cells))
        print(f"icon-{size}.png")
