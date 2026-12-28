"""Shapes: checking them, measuring them, and turning masks into outlines."""

import numpy as np
from PIL import Image, ImageDraw

IMAGE_KINDS = ("box", "poly", "mask", "line", "key", "tag")
VOICE_KINDS = ("seg", "flag", "freq", "tag")
RATINGS = ("rough", "breathy", "strained")


class BadShape(ValueError):
    pass


def num(v, lo: float, hi: float, digits: int = 2) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not -1e15 < v < 1e15:  # also refuses "not a number"
        raise BadShape("A position is not a number.")
    return round(float(min(hi, max(lo, v))), digits)


def points(raw, w: float, h: float, least: int, most: int = 5000) -> list:
    if not isinstance(raw, list) or not least <= len(raw) <= most:
        raise BadShape("A shape has too few or too many points.")
    out = []
    for p in raw:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            raise BadShape("A point is incomplete.")
        out.append([num(p[0], 0, w), num(p[1], 0, h)])
    return out


def clean(kind: str, d, width=None, height=None, duration=None) -> dict:
    """Returns a safe copy of a shape's data, kept inside the file, or raises BadShape."""
    if not isinstance(d, dict):
        raise BadShape("A label has no position.")
    if kind == "tag":
        return {}
    if width and height:
        if kind == "box":
            x, y = num(d.get("x"), 0, width), num(d.get("y"), 0, height)
            x2, y2 = num(d.get("x") + num(d.get("w"), 0, 1e7), 0, width), num(d.get("y") + num(d.get("h"), 0, 1e7), 0, height)
            if x2 - x < 0.5 or y2 - y < 0.5:
                raise BadShape("A box is too small or outside the image.")
            return {"x": x, "y": y, "w": round(x2 - x, 2), "h": round(y2 - y, 2)}
        if kind == "poly":
            return {"pts": points(d.get("pts"), width, height, 3)}
        if kind == "line":
            return {"pts": points(d.get("pts"), width, height, 2)}
        if kind == "key":
            raw = d.get("pts")
            if not isinstance(raw, list) or not 1 <= len(raw) <= 200:
                raise BadShape("Keypoints are missing.")
            out = []  # v: 0 = not in the picture, 1 = hidden behind something, 2 = visible
            for p in raw:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    raise BadShape("A keypoint is incomplete.")
                v = p[2] if len(p) > 2 else 2
                if v not in (0, 1, 2):
                    raise BadShape("A keypoint has an unknown state.")
                out.append([num(p[0], 0, width), num(p[1], 0, height), v] if v else [0, 0, 0])
            if not any(p[2] for p in out):
                raise BadShape("Place at least one keypoint.")
            return {"pts": out}
        if kind == "mask":
            x, y, w, h = (d.get(k) for k in ("x", "y", "w", "h"))
            rle = d.get("rle")
            if not all(isinstance(v, int) and not isinstance(v, bool) for v in (x, y, w, h)) or x < 0 or y < 0 or w < 1 or h < 1 or x + w > width or y + h > height:
                raise BadShape("A painted area is outside the image.")
            if not isinstance(rle, list) or len(rle) > 2_000_000 or any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in rle) or sum(rle) != w * h or sum(rle[1::2]) < 1:
                raise BadShape("A painted area is damaged.")
            return {"x": x, "y": y, "w": w, "h": h, "rle": rle}
    if duration:
        if kind == "flag":
            return {"t": num(d.get("t"), 0, duration, 4)}
        if kind in ("seg", "freq"):
            a, b = num(d.get("a"), 0, duration, 4), num(d.get("b"), 0, duration, 4)
            if b - a < 0.001:
                raise BadShape("A segment is too short.")
            out = {"a": a, "b": b}
            if d.get("ch") in (0, 1) and not isinstance(d.get("ch"), bool):
                out["ch"] = d["ch"]
            if kind == "freq":
                out |= {"lo": num(d.get("lo"), 0, 200_000, 1), "hi": num(d.get("hi"), 0, 200_000, 1)}
                if out["hi"] - out["lo"] < 1:
                    raise BadShape("A frequency box is too flat.")
            r = d.get("r")
            if isinstance(r, dict):
                r = {k: r[k] for k in RATINGS if r.get(k) in (0, 1, 2, 3) and not isinstance(r.get(k), bool)}
                if r:
                    out["r"] = r
            return out
    raise BadShape("This kind of label does not fit this file.")


# ---- masks. "rle" counts pixels row by row inside the shape's own frame, starting with empty ones.
def mask_of(d: dict) -> np.ndarray:
    runs = np.asarray(d["rle"], dtype=np.int64)
    return np.repeat(np.arange(len(runs)) % 2 == 1, runs).reshape(d["h"], d["w"])


def to_rle(m: np.ndarray) -> list[int]:
    f = np.concatenate([[False], m.ravel(), [False]])
    edge = np.flatnonzero(f[1:] != f[:-1])
    runs = np.diff(np.concatenate([[0], edge, [m.size]])).tolist()
    return runs if runs[-1] else runs[:-1]


def pack(m: np.ndarray) -> dict | None:
    """A full-size mask as label data, or None when it is empty."""
    ys, xs = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0))
    if not len(ys):
        return None
    y, x, h, w = int(ys[0]), int(xs[0]), int(ys[-1] - ys[0] + 1), int(xs[-1] - xs[0] + 1)
    return {"x": x, "y": y, "w": w, "h": h, "rle": to_rle(m[y : y + h, x : x + w])}


def full_mask(kind: str, d: dict, w: int, h: int) -> np.ndarray:
    """Any area shape as a picture-sized mask."""
    if kind == "mask":
        m = np.zeros((h, w), bool)
        m[d["y"] : d["y"] + d["h"], d["x"] : d["x"] + d["w"]] = mask_of(d)
        return m
    if kind == "box":
        m = np.zeros((h, w), bool)
        m[round(d["y"]) : max(round(d["y"]) + 1, round(d["y"] + d["h"])), round(d["x"]) : max(round(d["x"]) + 1, round(d["x"] + d["w"]))] = True
        return m
    if kind == "poly":
        return fill_polygon(d["pts"], w, h)
    im = Image.new("1", (w, h))
    if kind == "line":
        ImageDraw.Draw(im).line([(p[0] - 0.5, p[1] - 0.5) for p in d["pts"]], fill=1, width=max(1, round(max(w, h) / 400)))
    return np.asarray(im)


def fill_polygon(pts, w: int, h: int) -> np.ndarray:
    """A pixel belongs to the shape when its centre is inside. Drawing libraries also paint the border, which makes areas too big."""
    flips = np.zeros((h, w + 1), np.int32)
    p = np.asarray(pts, float)[:, :2]
    for (x1, y1), (x2, y2) in zip(p, np.roll(p, -1, 0)):
        if y1 == y2:
            continue
        lo, hi = sorted((y1, y2))
        rows = np.arange(max(0, int(np.ceil(lo - 0.5))), min(h, int(np.ceil(hi - 0.5))))
        x = x1 + (rows + 0.5 - y1) * (x2 - x1) / (y2 - y1)
        flips[rows, np.clip(np.ceil(x - 0.5), 0, w).astype(int)] += 1
    return np.cumsum(flips, 1)[:, :w] % 2 == 1


def bounds(kind: str, d: dict) -> tuple[float, float, float, float] | None:
    """x, y, width, height."""
    if kind in ("box", "mask"):
        return d["x"], d["y"], d["w"], d["h"]
    pts = [p for p in d.get("pts", []) if len(p) < 3 or p[2]]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def area(kind: str, d: dict) -> float:
    if kind == "box":
        return d["w"] * d["h"]
    if kind == "mask":
        return float(sum(d["rle"][1::2]))
    if kind == "poly":
        p = np.asarray(d["pts"])
        x, y = p[:, 0], p[:, 1]
        return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)
    return 0.0


def simplify(p: np.ndarray, tol: float) -> np.ndarray:
    """Douglas and Peucker's method, without recursion."""
    if len(p) < 4:
        return p
    keep = np.zeros(len(p), bool)
    keep[[0, -1]] = True
    todo = [(0, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        s, seg = p[a], p[b] - p[a]
        q = p[a + 1 : b] - s
        n = float(np.hypot(*seg))
        dist = np.abs(seg[0] * q[:, 1] - seg[1] * q[:, 0]) / n if n else np.hypot(q[:, 0], q[:, 1])
        i = int(dist.argmax())
        if dist[i] > tol:
            keep[a + 1 + i] = True
            todo += [(a, a + 1 + i), (a + 1 + i, b)]
    return p[keep]


def outlines(m: np.ndarray, x0: float = 0, y0: float = 0, tol: float = 0.8) -> list[list[list[float]]]:
    """The outer edges of every separate part of a mask, following pixel borders. Holes are left out."""
    g = np.pad(m, 1).astype(np.int8)
    nxt: dict[tuple[int, int], list[tuple[int, int]]] = {}
    # Walk with the filled side always on the right, so outer edges run clockwise on screen.
    v, h = g[1:, :] - g[:-1, :], g[:, 1:] - g[:, :-1]
    for y, x in np.argwhere(v == 1).tolist():
        nxt.setdefault((x, y + 1), []).append((x + 1, y + 1))
    for y, x in np.argwhere(v == -1).tolist():
        nxt.setdefault((x + 1, y + 1), []).append((x, y + 1))
    for y, x in np.argwhere(h == 1).tolist():
        nxt.setdefault((x + 1, y + 1), []).append((x + 1, y))
    for y, x in np.argwhere(h == -1).tolist():
        nxt.setdefault((x + 1, y), []).append((x + 1, y + 1))
    out = []
    while nxt:
        start = next(iter(nxt))
        loop, cur, came = [start], start, None
        while True:
            ways = nxt[cur]
            k = 0
            if len(ways) > 1 and came:  # two parts touch at a corner: turn right, which keeps them apart
                d = (cur[0] - came[0], cur[1] - came[1])
                right = (cur[0] - d[1], cur[1] + d[0])
                k = ways.index(right) if right in ways else 0
            step = ways.pop(k)
            if not ways:
                del nxt[cur]
            came, cur = cur, step
            if cur == start:
                break
            loop.append(cur)
        p = np.asarray(loop, float)
        x, y = p[:, 0], p[:, 1]
        if np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)) <= 0:  # runs the other way: a hole
            continue
        far = int(np.hypot(*(p - p[0]).T).argmax())
        s = np.concatenate([simplify(p[: far + 1], tol)[:-1], simplify(np.concatenate([p[far:], p[:1]]), tol)[:-1]]) if len(p) > 4 else p
        if len(s) >= 3:
            out.append((s - 1 + [x0, y0]).round(2).tolist())
    return sorted(out, key=lambda q: -area("poly", {"pts": q}))


def outline_of(kind: str, d: dict) -> list[list[list[float]]]:
    if kind == "box":
        x, y, w, h = d["x"], d["y"], d["w"], d["h"]
        return [[[x, y], [x + w, y], [x + w, y + h], [x, y + h]]]
    if kind == "poly":
        return [d["pts"]]
    if kind == "mask":
        return outlines(mask_of(d), d["x"], d["y"])
    return []


# ---- agreement between two people
def iou(a: tuple[str, dict], b: tuple[str, dict], w: int, h: int) -> float:
    if a[0] == b[0] == "box":
        p, q = a[1], b[1]
        iw = min(p["x"] + p["w"], q["x"] + q["w"]) - max(p["x"], q["x"])
        ih = min(p["y"] + p["h"], q["y"] + q["h"]) - max(p["y"], q["y"])
        i = max(0, iw) * max(0, ih)
        return i / (p["w"] * p["h"] + q["w"] * q["h"] - i)
    k = min(1.0, 512 / max(w, h))  # compare outlines on a small copy
    ma, mb = (full_mask(kind, d, w, h)[:: max(1, round(1 / k)), :: max(1, round(1 / k))] for kind, d in (a, b))
    both = np.count_nonzero(ma & mb)
    return both / max(1, np.count_nonzero(ma | mb))


def overlap(a: dict, b: dict) -> float:
    i = max(0, min(a["b"], b["b"]) - max(a["a"], b["a"]))
    return i / (max(a["b"], b["b"]) - min(a["a"], b["a"]) or 1)
