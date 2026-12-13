import numpy as np

GRID = 16
SCALE = 4


def _segment(x, y, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = np.clip(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(x - ax - t * dx, y - ay - t * dy)


def _box(x, y, x0, y0, x1, y1, r):
    cx, cy, hw, hh = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    dx = np.maximum(np.abs(x - cx) - hw + r, 0)
    dy = np.maximum(np.abs(y - cy) - hh + r, 0)
    return np.hypot(dx, dy) <= r


def _lines(x, y, points, width=1.6):
    pairs = zip(points, points[1:])
    return np.any([_segment(x, y, *a, *b) <= width / 2 for a, b in pairs], axis=0)


def _mask(kind, x, y):
    if kind == "copy":
        front = _box(x, y, 6, 6, 14, 14, 2) & ~_box(x, y, 7.5, 7.5, 12.5, 12.5, 0.8)
        back = _box(x, y, 2, 2, 10, 10, 2) & ~_box(x, y, 3.5, 3.5, 8.5, 8.5, 0.8) & ~_box(x, y, 5, 5, 15, 15, 2)
        return front | back
    if kind == "play":
        return (x >= 4.5) & (y - 8 <= (13 - x) * 4.5 / 8.5) & (8 - y <= (13 - x) * 4.5 / 8.5)
    if kind == "stop":
        return _box(x, y, 3.5, 3.5, 12.5, 12.5, 2)
    if kind == "close":
        return _lines(x, y, [(4, 4), (12, 12)]) | _lines(x, y, [(12, 4), (4, 12)])
    if kind == "new":
        return _lines(x, y, [(8, 3), (8, 13)]) | _lines(x, y, [(3, 8), (13, 8)])
    if kind == "check":
        return _lines(x, y, [(3, 8.5), (6.5, 12), (13, 4.5)])
    raise ValueError(kind)


def _rgb(color):
    return np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], float)


def image(tk, kind, color, bg, size=GRID):
    """A size x size PhotoImage of the icon, drawn on a 16 unit grid, antialiased against bg."""
    n = size * SCALE
    y, x = (np.mgrid[0:n, 0:n] + 0.5) * GRID / n
    alpha = _mask(kind, x, y).reshape(size, SCALE, size, SCALE).mean(axis=(1, 3))
    pixels = (_rgb(bg) + (_rgb(color) - _rgb(bg)) * alpha[..., None]).round().astype(int)
    rows = " ".join("{" + " ".join(f"#{r:02x}{g:02x}{b:02x}" for r, g, b in row) + "}" for row in pixels)
    img = tk.PhotoImage(width=size, height=size)
    img.put(rows)
    return img
