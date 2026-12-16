"""The grove mark: three pixel-art trees on a 20 x 20 grid.

The splash screen, the logo files (scripts/make_logo.py) and the website all draw it from here.
One flat colour; where trees overlap, the one in front cuts a one-pixel gap into the one behind.
"""

from __future__ import annotations

import math
from functools import lru_cache

SIZE = 20

# Pixel circles, row by row: (offset, width)
_D8 = [(2, 4), (1, 6), (0, 8), (0, 8), (0, 8), (0, 8), (1, 6), (2, 4)]
_D10 = [(3, 4), (1, 8), (1, 8), (0, 10), (0, 10), (0, 10), (0, 10), (1, 8), (1, 8), (3, 4)]

Cell = tuple[int, int]


def _crown(rows: list[tuple[int, int]], x: int, y: int) -> set[Cell]:
    return {(x + off + k, y + r) for r, (off, width) in enumerate(rows) for k in range(width)}


def _trunk(x: int, y: int, w: int, h: int) -> set[Cell]:
    return {(i, j) for i in range(x, x + w) for j in range(y, y + h)}


# Back to front, with when each shape starts growing and for how long (fractions of the animation).
_SHAPES: list[tuple[str, set[Cell], float, float]] = [
    ("trunk", _trunk(3, 16, 2, 4), 0.22, 0.14),  # left
    ("crown", _crown(_D8, 0, 7), 0.36, 0.24),
    ("trunk", _trunk(15, 15, 2, 5), 0.30, 0.16),  # right
    ("crown", _crown(_D8, 12, 6), 0.46, 0.24),
    ("trunk", _trunk(9, 12, 2, 8), 0.00, 0.26),  # middle
    ("crown", _crown(_D10, 5, 0), 0.24, 0.34),
]


def _near(cells: set[Cell]) -> set[Cell]:
    return cells | {(i + di, j + dj) for i, j in cells for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))}


@lru_cache(maxsize=1)
def pixels() -> dict[Cell, float]:
    """(column, row) of every lit pixel -> when it appears while the mark grows (0..1).

    Trunks grow up from the ground; crowns grow outwards from their middle.
    """
    lit: dict[Cell, float] = {}
    for kind, cells, start, span in _SHAPES:
        for c in _near(cells):
            lit.pop(c, None)  # the gap this shape cuts into the ones behind it
        if kind == "trunk":
            top = min(j for _, j in cells)
            bottom = max(j for _, j in cells)
            for i, j in cells:
                lit[(i, j)] = start + span * (bottom - j) / max(1, bottom - top)
        else:
            cx = sum(i for i, _ in cells) / len(cells) + 0.5
            cy = sum(j for _, j in cells) / len(cells) + 0.5
            far = max(math.dist((i + 0.5, j + 0.5), (cx, cy)) for i, j in cells)
            for i, j in cells:
                lit[(i, j)] = start + span * math.dist((i + 0.5, j + 0.5), (cx, cy)) / far
    end = max(lit.values())
    return {c: t / end for c, t in sorted(lit.items(), key=lambda kv: (kv[0][1], kv[0][0]))}


def rows(cells: dict[Cell, float] | set[Cell] | None = None) -> list[tuple[int, int, int]]:
    """The lit pixels as horizontal runs (x, y, width): fewer shapes for an SVG."""
    lit = set(cells if cells is not None else pixels())
    runs = []
    for j in range(SIZE):
        i = 0
        while i < SIZE:
            if (i, j) in lit:
                start = i
                while (i, j) in lit:
                    i += 1
                runs.append((start, j, i - start))
            else:
                i += 1
    return runs
