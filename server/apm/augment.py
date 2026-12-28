"""Makes changed copies of images and recordings, and moves every label to match.

Everything random comes from one seed, so the same recipe always gives the same copies.
"""
import hashlib
import io
import re
import zlib
from dataclasses import dataclass, field
from fractions import Fraction
from types import SimpleNamespace
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
from scipy.signal import butter, fftconvolve, resample_poly, sosfilt

from . import shapes

# name: (kind, default, least, most). "chance" means a share of the copies, "upto" a strength chosen at random up to the value.
IMAGE_STEPS = {"flip": ("chance", 50, 5, 100), "rotate": ("upto", 10, 1, 45), "light": ("upto", 40, 5, 80), "blur": ("upto", 3, 1, 12), "noise": ("upto", 10, 1, 40), "cutout": ("upto", 4, 1, 12),
               "flipv": ("chance", 50, 5, 100), "zoom": ("upto", 20, 2, 60), "slant": ("upto", 8, 1, 25), "contrast": ("upto", 30, 5, 80), "hue": ("upto", 15, 2, 90), "colour": ("upto", 40, 5, 100), "grey": ("chance", 15, 5, 100), "motion": ("upto", 6, 2, 25), "mosaic": ("chance", 25, 5, 100)}
VOICE_STEPS = {"noise": ("upto", 40, 5, 100), "echo": ("upto", 40, 5, 100), "speed": ("upto", 10, 2, 30), "pitch": ("upto", 2, 0.5, 6), "volume": ("upto", 6, 1, 18), "shift": ("upto", 0.5, 0.1, 5),
               "phone": ("chance", 25, 5, 100), "gaps": ("upto", 3, 1, 10), "bands": ("upto", 2, 1, 5)}
KEEP = 0.25  # a label survives when at least this much of it is still in view


@dataclass
class Ann:
    uid: str
    kind: str
    label_id: int | None
    data: dict
    text: str | None = None
    source: str = "person"


def ann(a: Any) -> Ann:
    return Ann(a.uid, a.kind, a.label_id, a.data, a.text, a.source)


def clean_recipe(kind: str, steps: dict) -> dict:
    known = IMAGE_STEPS if kind == "image" else VOICE_STEPS
    out = {}
    for k, v in steps.items():
        if k not in known or isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("The recipe has a change the app does not know.")
        _, _, lo, hi = known[k]
        if not lo <= v <= hi:
            raise ValueError("One of the strengths is outside its range.")
        out[k] = v
    return out


def rng_for(seed: int, key: str, copy: int) -> np.random.Generator:
    return np.random.default_rng([seed & 0xFFFFFFFF, zlib.crc32(key.encode()), copy])


def draw(kind: str, steps: dict, rng: np.random.Generator) -> dict:
    """Which changes this copy gets, and how strong. Every copy gets at least one."""
    known = IMAGE_STEPS if kind == "image" else VOICE_STEPS
    out: dict[str, float] = {}
    for k in known:  # a fixed order, so adding a change does not reshuffle the others
        use, amount = rng.random(), rng.random()
        if k not in steps:
            continue
        if known[k][0] == "chance":
            if use * 100 < steps[k]:
                out[k] = 1.0
        elif use < 0.6:
            out[k] = steps[k] * (0.25 + 0.75 * amount)
    if not out and steps:
        soft = [k for k in steps if known[k][0] == "upto"] or list(steps)
        k = soft[int(rng.integers(len(soft)))]
        out[k] = 1.0 if known[k][0] == "chance" else steps[k] * (0.25 + 0.75 * rng.random())
    return out


# ---------------------------------------------------------------- left and right
SIDES = [("left", "right"), ("يسار", "يمين"), ("أيسر", "أيمن"), ("يسرى", "يمنى")]


def other_side(name: str) -> str | None:
    """"Left ear" gives "Right ear". None when the name has no side."""
    for a, b in SIDES:
        for x, y in ((a, b), (b, a)):
            m = re.search(rf"(?<![^\W_]){x}(?![^\W_])" if x.isascii() else x, name, re.I)
            if m:
                w = m.group(0)
                y = y.upper() if w.isupper() and w.isascii() else y.capitalize() if w[0].isupper() and w.isascii() else y
                return name[: m.start()] + y + name[m.end() :]
    return None


def side_swaps(labels, skeleton: dict | None) -> tuple[dict[int, int], list[int] | None, list[str]]:
    """Labels and points that trade places when an image is flipped, and the ones with no partner."""
    by, swap, alone = {x.name.strip().lower(): x.id for x in labels}, {}, []
    for x in labels:
        o = other_side(x.name)
        if o:
            if o.strip().lower() in by:
                swap[x.id] = by[o.strip().lower()]
            else:
                alone.append(x.name)
    order = None
    if skeleton:
        names = [n.strip().lower() for n in skeleton["points"]]
        order = list(range(len(names)))
        for i, n in enumerate(skeleton["points"]):
            o = other_side(n)
            if o:
                if o.strip().lower() in names:
                    order[i] = names.index(o.strip().lower())
                else:
                    alone.append(n)
    return swap, order, alone


# ---------------------------------------------------------------- moving image labels
def clip_polygon(p: np.ndarray, w: float, h: float) -> np.ndarray:
    for axis, edge, keep_low in ((0, 0, False), (0, w, True), (1, 0, False), (1, h, True)):
        if not len(p):
            break
        d = (edge - p[:, axis]) if keep_low else (p[:, axis] - edge)
        q, e = np.roll(p, -1, 0), np.roll(d, -1)
        out = []
        for a, b, da, dbb in zip(p, q, d, e):
            if da >= 0:
                out.append(a)
            if (da >= 0) != (dbb >= 0):
                out.append(a + (b - a) * da / (da - dbb))
        p = np.array(out).reshape(-1, 2)
    return p


def clip_line(p: np.ndarray, w: float, h: float) -> np.ndarray:
    """The longest piece of the line that is still in view."""
    pieces, now = [], []
    for a, b in zip(p[:-1], p[1:]):
        t0, t1, d = 0.0, 1.0, b - a
        for q, r in ((-d[0], a[0]), (d[0], w - a[0]), (-d[1], a[1]), (d[1], h - a[1])):
            if q == 0:
                if r < 0:
                    t0, t1 = 1.0, 0.0
            elif q < 0:
                t0 = max(t0, r / q)
            else:
                t1 = min(t1, r / q)
        if t0 >= t1:
            if len(now) > 1:
                pieces.append(now)
            now = []
            continue
        if t0 > 0 and len(now) > 1:
            pieces.append(now)
            now = []
        if not now or t0 > 0:
            now = [a + d * t0]
        now.append(a + d * t1)
        if t1 < 1:
            pieces.append(now)
            now = []
    if len(now) > 1:
        pieces.append(now)
    if not pieces:
        return np.zeros((0, 2))
    return np.array(max(pieces, key=lambda s: np.hypot(*np.diff(np.array(s), axis=0).T).sum()))


def poly_area(p: np.ndarray) -> float:
    return 0.0 if len(p) < 3 else float(abs(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1))) / 2)


def move_image_label(a: Ann, m: np.ndarray, size: tuple[int, int], out: tuple[int, int], order: list[int] | None = None) -> Ann | None:
    """Moves one label through the same change as the picture. None when too little of it is left."""
    w, h = out
    go = lambda p: np.asarray(p, float) @ m[:, :2].T + m[:, 2]  # noqa: E731
    d: dict
    if a.kind == "tag":
        return Ann(a.uid, "tag", a.label_id, {}, a.text, a.source)
    if a.kind == "box":
        x, y, bw, bh = (a.data[k] for k in "xywh")
        p = go([[x, y], [x + bw, y], [x + bw, y + bh], [x, y + bh]])
        q = clip_polygon(p, w, h)
        if poly_area(q) < KEEP * poly_area(p) or len(q) < 3:
            return None
        lo, hi = q.min(0), q.max(0)
        d = {"x": lo[0], "y": lo[1], "w": hi[0] - lo[0], "h": hi[1] - lo[1]}
    elif a.kind == "poly":
        p = go(a.data["pts"])
        q = clip_polygon(p, w, h)
        if poly_area(q) < KEEP * poly_area(p) or len(q) < 3:
            return None
        d = {"pts": q.tolist()}
    elif a.kind == "line":
        p = go(a.data["pts"])
        q = clip_line(p, w, h)
        long = lambda s: np.hypot(*np.diff(s, axis=0).T).sum() if len(s) > 1 else 0  # noqa: E731
        if long(q) < KEEP * long(p) or len(q) < 2:
            return None
        d = {"pts": q.tolist()}
    elif a.kind == "key":
        raw = a.data["pts"]
        if order and len(order) == len(raw):
            raw = [raw[i] for i in order]
        pts = []
        for x, y, v in raw:
            u = go([[x, y]])[0]
            pts.append([float(u[0]), float(u[1]), v] if v and 0 <= u[0] <= w and 0 <= u[1] <= h else [0, 0, 0])
        if not any(p[2] for p in pts):
            return None
        d = {"pts": pts}
    else:
        full = Image.fromarray(shapes.full_mask("mask", a.data, *size).astype(np.uint8) * 255)
        new = np.asarray(warp(full, m, out, 0, Image.Resampling.NEAREST)) > 127
        d = shapes.pack(new)
        if d is None or new.sum() < KEEP * shapes.area("mask", a.data) * abs(np.linalg.det(m[:, :2])):
            return None
    try:
        return Ann(a.uid, a.kind, a.label_id, shapes.clean(a.kind, d, w, h), a.text, a.source)
    except shapes.BadShape:
        return None


def warp(im: Image.Image, m: np.ndarray, out: tuple[int, int], fill, how=Image.Resampling.BICUBIC) -> Image.Image:
    a = np.linalg.inv(np.vstack([m, [0, 0, 1]]))
    return im.transform(out, Image.Transform.AFFINE, tuple(a[:2].ravel()), how, fillcolor=fill)


def geometry(use: dict, w: int, h: int, rng: np.random.Generator) -> np.ndarray:
    """One matrix for flipping, turning, slanting and zooming, around the middle."""
    sign = lambda: 1 if rng.random() < 0.5 else -1  # noqa: E731
    turn, sx, sy, ox, oy = np.radians(use.get("rotate", 0)) * sign(), np.tan(np.radians(use.get("slant", 0))) * sign(), 0.0, rng.uniform(-1, 1), rng.uniform(-1, 1)
    m = np.diag([-1.0 if "flip" in use else 1.0, -1.0 if "flipv" in use else 1.0])
    m = np.array([[1, sx], [sy, 1]]) @ m
    m = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]) @ m
    z = 1 / (1 - use.get("zoom", 0) / 100)
    m = m * z
    mid = np.array([w / 2, h / 2])
    slack = (z - 1) / 2 * np.array([w, h])
    return np.column_stack([m, mid - m @ mid + slack * [ox, oy]])


def colours(im: Image.Image, use: dict, rng: np.random.Generator) -> Image.Image:
    sign = lambda: 1 if rng.random() < 0.5 else -1  # noqa: E731
    signs = [sign() for _ in range(5)]
    if "light" in use:
        im = ImageEnhance.Brightness(im).enhance(1 - use["light"] / 100 if signs[0] < 0 else 1 + use["light"] / 100)
    if "contrast" in use:
        im = ImageEnhance.Contrast(im).enhance(1 + signs[1] * use["contrast"] / 100)
    if "colour" in use:
        im = ImageEnhance.Color(im).enhance(1 + signs[2] * use["colour"] / 100)
    if "hue" in use:
        x = np.asarray(im.convert("HSV")).copy()
        x[..., 0] = (x[..., 0].astype(int) + round(signs[3] * use["hue"] / 360 * 256)) % 256
        im = Image.fromarray(x, "HSV").convert("RGB")
    if "grey" in use:
        im = im.convert("L").convert("RGB")
    scale = max(im.size) / 1000  # strengths are for a picture 1000 pixels wide, so a preview looks like the result
    if "blur" in use:
        im = im.filter(ImageFilter.GaussianBlur(use["blur"] * scale))
    if "motion" in use:
        n = max(2, round(use["motion"] * 2 * scale))
        a = rng.uniform(0, np.pi)
        k = np.zeros((2 * n + 1, 2 * n + 1), np.float32)
        t = np.linspace(-n, n, 8 * n)
        np.add.at(k, (np.round(n + t * np.sin(a)).astype(int), np.round(n + t * np.cos(a)).astype(int)), 1)
        k = (k > 0) / (k > 0).sum()
        x = np.asarray(im, np.float32)
        im = Image.fromarray(np.stack([fftconvolve(np.pad(x[..., c], n, mode="edge"), k, "valid") for c in range(3)], -1).clip(0, 255).astype(np.uint8))
    if "noise" in use:
        x = np.asarray(im, np.float32)
        im = Image.fromarray((x + rng.normal(0, use["noise"] * 2.55, x.shape[:2] + (1,)) * 0.7 + rng.normal(0, use["noise"] * 2.55, x.shape) * 0.5).clip(0, 255).astype(np.uint8))
    return im


def patches(use: dict, w: int, h: int, rng: np.random.Generator) -> list[tuple[int, int, int, int]]:
    out = []
    for _ in range(round(use.get("cutout", 0))):
        pw, ph = rng.uniform(0.06, 0.16) * w, rng.uniform(0.06, 0.16) * h
        x, y = rng.uniform(0, w - pw), rng.uniform(0, h - ph)
        out.append((round(x), round(y), round(x + pw), round(y + ph)))
    return out


def hidden(a: Ann, holes: list, w: int, h: int) -> bool:
    """Whether the patches cover so much of a label that it no longer belongs."""
    if not holes or a.kind in ("tag", "line", "key"):
        return False
    x, y, bw, bh = shapes.bounds(a.kind, a.data)
    g = np.zeros((40, 40), bool)
    xs, ys = x + (np.arange(40) + 0.5) / 40 * bw, y + (np.arange(40) + 0.5) / 40 * bh
    for x1, y1, x2, y2 in holes:
        g |= ((ys >= y1) & (ys < y2))[:, None] & ((xs >= x1) & (xs < x2))[None]
    return g.mean() > 1 - KEEP


@dataclass
class Picture:
    im: Image.Image
    anns: list[Ann]


@dataclass
class Rules:
    """What flipping does to names."""
    swap: dict[int, int] = field(default_factory=dict)
    order: list[int] | None = None


def image_copy(src: Picture, steps: dict, rng: np.random.Generator, rules: Rules, others=None) -> Picture:
    """One changed copy. "others" gives more training pictures for a mosaic."""
    use = draw("image", steps, rng)
    w, h = src.im.size
    if "mosaic" in use:
        more = others(rng) if others else []
        if more:
            src = mosaic([src, *more], w, h, rng)
    m = geometry(use, w, h, rng)
    im, anns = src.im, src.anns
    if any(k in use for k in ("flip", "flipv", "rotate", "slant", "zoom")):
        im = warp(im, m, (w, h), (114, 114, 114))
        mirrored = ("flip" in use) != ("flipv" in use)
        moved = [move_image_label(a, m, (w, h), (w, h), rules.order if mirrored else None) for a in anns]
        anns = [a for a in moved if a]
        if mirrored:
            for a in anns:
                a.label_id = rules.swap.get(a.label_id, a.label_id)
    im = colours(im, use, rng)
    holes = patches(use, w, h, rng)
    for x1, y1, x2, y2 in holes:
        im.paste((114, 114, 114), (x1, y1, x2, y2))
    anns = [a for a in anns if not hidden(a, holes, w, h)]
    if holes:  # a point behind a patch is still there, but cannot be seen
        for a in anns:
            if a.kind == "key":
                a.data = {"pts": [[x, y, 1 if v == 2 and any(x1 <= x < x2 and y1 <= y < y2 for x1, y1, x2, y2 in holes) else v] for x, y, v in a.data["pts"]]}
    return Picture(im, anns)


def mosaic(four: list[Picture], w: int, h: int, rng: np.random.Generator) -> Picture:
    cx, cy = int(rng.uniform(0.35, 0.65) * w), int(rng.uniform(0.35, 0.65) * h)
    out, anns = Image.new("RGB", (w, h), (114, 114, 114)), []
    for i, (x1, y1, x2, y2) in enumerate(((0, 0, cx, cy), (cx, 0, w, cy), (0, cy, cx, h), (cx, cy, w, h))):
        p = four[i % len(four)]
        bw, bh = x2 - x1, y2 - y1
        if bw < 1 or bh < 1:  # a picture only a few pixels wide has no room for four
            continue
        s = max(bw / p.im.width, bh / p.im.height)
        ox, oy = rng.uniform(0, 1) * (bw - p.im.width * s), rng.uniform(0, 1) * (bh - p.im.height * s)
        m = np.array([[s, 0, ox], [0, s, oy]])
        out.paste(warp(p.im, m, (bw, bh), (114, 114, 114), Image.Resampling.BILINEAR), (x1, y1))
        for a in p.anns:
            b = move_image_label(a, m, p.im.size, (bw, bh))
            if b and b.kind != "tag":
                b = move_image_label(b, np.array([[1.0, 0, x1], [0, 1, y1]]), (bw, bh), (w, h))
            if b and not (b.kind == "tag" and any(q.kind == "tag" and q.label_id == b.label_id and q.text == b.text for q in anns)):
                b.uid = hashlib.md5(f"{i}{b.uid}".encode()).hexdigest()[:16] if i else b.uid
                anns.append(b)
    return Picture(out, anns)


def shrink(p: Picture, most: int) -> Picture:
    s = min(1.0, most / max(p.im.size))
    if s == 1:
        return p
    size = (max(1, round(p.im.width * s)), max(1, round(p.im.height * s)))
    m = np.array([[size[0] / p.im.width, 0, 0], [0, size[1] / p.im.height, 0.0]])
    return Picture(p.im.resize(size, Image.Resampling.BILINEAR), [b for a in p.anns if (b := move_image_label(a, m, p.im.size, size))])


# ---------------------------------------------------------------- voice
@dataclass
class Clip:
    x: np.ndarray  # channels by samples, from -1 to 1
    rate: int
    anns: list[Ann]

    @property
    def seconds(self) -> float:
        return self.x.shape[1] / self.rate


def stretch(x: np.ndarray, rate: int, speed: float) -> np.ndarray:
    """Faster or slower at the same pitch. Short overlapping pieces are taken from where they belong in time, moved by
    at most 8 ms so that the waves line up. That keeps every moment within a few milliseconds of its label."""
    hop, reach = round(0.016 * rate), round(0.008 * rate)
    size, n = 2 * hop, round(x.shape[1] / speed)
    thin = max(1, rate // 16000)  # comparing at 16 kHz is enough, and quicker
    pad = np.pad(x, ((0, 0), (size + reach, 2 * size + 2 * reach)))
    mono, at0 = pad.mean(0), size + reach
    win = (0.5 - 0.5 * np.cos(2 * np.pi * (np.arange(size) + 0.5) / size)).astype(np.float32)
    out = np.zeros((len(x), n + 2 * size), np.float32)
    last = None
    for k in range(-1, n // hop + 1):
        want = at0 + round(k * hop * speed)
        p = want
        if last is not None:
            goal = mono[last + hop : last + hop + size : thin]
            near = np.lib.stride_tricks.sliding_window_view(mono[want - reach : want + reach + size : thin], len(goal))[: 2 * reach // thin + 1]
            power = np.sqrt((near * near).sum(1) * (goal @ goal))
            if power.max() > 1e-6:
                p = want - reach + int((near @ goal / (power + 1e-9)).argmax()) * thin
        out[:, k * hop + hop : k * hop + hop + size] += pad[:, p : p + size] * win
        last = p
    return out[:, hop : hop + n]


def resample(x: np.ndarray, ratio: float) -> np.ndarray:
    """Plays the samples "ratio" times faster, which raises the pitch by as much."""
    f = Fraction(1 / ratio).limit_denominator(400)
    return resample_poly(x, f.numerator, f.denominator, axis=1).astype(np.float32)


def fit(x: np.ndarray, n: int) -> np.ndarray:
    return x[:, :n] if x.shape[1] >= n else np.pad(x, ((0, 0), (0, n - x.shape[1])))


def level(x: np.ndarray) -> float:
    """How loud the sound is where there is sound."""
    p = np.mean(x, 0)
    n = max(1, len(p) // 400)
    r = np.sqrt(np.mean(p[: len(p) // n * n].reshape(-1, n) ** 2, 1))
    return float(np.percentile(r, 85)) or 1e-4


def move_voice_label(a: Ann, stretch: float, shift: float, high: float, seconds: float, nyquist: float) -> Ann | None:
    d = dict(a.data)
    if a.kind == "flag":
        t = d["t"] * stretch + shift
        if not 0 <= t <= seconds:
            return None
        d["t"] = t
    elif a.kind in ("seg", "freq"):
        s, e = d["a"] * stretch + shift, d["b"] * stretch + shift
        s2, e2 = max(0.0, s), min(seconds, e)
        if e2 - s2 < KEEP * (e - s):
            return None
        d |= {"a": s2, "b": e2}
        if a.kind == "freq":
            lo, hi = d["lo"] * high, d["hi"] * high
            if min(hi, nyquist) - lo < KEEP * (hi - lo):
                return None
            d |= {"lo": lo, "hi": min(hi, nyquist)}
    try:
        return Ann(a.uid, a.kind, a.label_id, shapes.clean(a.kind, d, duration=seconds), a.text, a.source)
    except shapes.BadShape:
        return None


def voice_copy(src: Clip, steps: dict, rng: np.random.Generator) -> Clip:
    use = draw("voice", steps, rng)
    signs = [1 if rng.random() < 0.5 else -1 for _ in range(4)]
    x, rate = src.x, src.rate
    n0 = x.shape[1]
    speed = 1 + signs[0] * use.get("speed", 0) / 100
    high = 2 ** (signs[1] * use.get("pitch", 0) / 12)
    if speed != 1 or high != 1:
        if high != 1:
            x = resample(x, high)
        x = fit(stretch(x, rate, x.shape[1] / (n0 / speed)), round(n0 / speed))
    shift = signs[2] * use.get("shift", 0)
    k = round(shift * rate)
    if k:
        n = x.shape[1]
        k = max(-n // 2, min(n // 2, k))
        x = np.pad(x, ((0, 0), (k, 0)))[:, :n] if k > 0 else np.pad(x[:, -k:], ((0, 0), (0, -k)))
        shift = k / rate
    x = x.astype(np.float32, copy=True)
    n = x.shape[1]
    if "echo" in use:
        long = 0.12 + use["echo"] / 100 * 0.9
        tail = rng.normal(0, 1, int(long * rate)) * np.exp(-6.9 * np.arange(int(long * rate)) / rate / long)
        tail[: int(0.004 * rate)] = 0
        tail *= (0.25 + 0.9 * use["echo"] / 100) / np.sqrt((tail**2).sum() + 1e-12)
        x = x + np.stack([fftconvolve(c, tail)[:n] for c in x]).astype(np.float32)
    if "bands" in use:
        for _ in range(round(use["bands"])):
            f = np.exp(rng.uniform(np.log(200), np.log(min(6000, rate * 0.4))))
            hi = min(rate * 0.48, f * rng.uniform(1.15, 1.5))
            x = sosfilt(butter(4, [f, hi], "bandstop", fs=rate, output="sos"), x, axis=1).astype(np.float32)
    if "volume" in use:
        x = x * 10 ** (signs[3] * use["volume"] / 20)
    now = level(x)
    if "noise" in use:
        f = np.fft.rfftfreq(n, 1 / rate)
        shape = 1 / np.sqrt(np.maximum(f, 40))
        z = np.fft.irfft((rng.normal(0, 1, len(f)) + 1j * rng.normal(0, 1, len(f))) * shape, n)
        x = x + (z / (z.std() + 1e-12) * now * 10 ** (-(38 - 0.33 * use["noise"]) / 20)).astype(np.float32)
    if "phone" in use:
        x = sosfilt(butter(4, [300, min(3400, rate * 0.45)], "bandpass", fs=rate, output="sos"), x, axis=1).astype(np.float32)
        peak = float(np.abs(x).max()) or 1.0
        y = np.sign(x) * np.log1p(255 * np.abs(x) / peak) / np.log(256)
        y = np.round(y * 127) / 127
        x = (np.sign(y) * (np.exp(np.abs(y) * np.log(256)) - 1) / 255 * peak).astype(np.float32)
    if "gaps" in use:
        for _ in range(round(use["gaps"])):
            size = int(rng.uniform(0.03, 0.1) * rate)
            a = int(rng.uniform(0, max(1, n - size)))
            fade = np.minimum(1, np.minimum(np.arange(size), size - np.arange(size)) / (0.004 * rate))
            x[:, a : a + size] *= (1 - fade[: x.shape[1] - a]).astype(np.float32)
    top = float(np.abs(x).max())
    if top > 0.99:
        x = x * (0.99 / top)
    seconds, limit = n / rate, 3400.0 if "phone" in use else rate / 2
    moved = [move_voice_label(a, 1 / speed, shift, high, seconds, limit) for a in src.anns]
    return Clip(x, rate, [a for a in moved if a])


# ---------------------------------------------------------------- advice
COLOUR = re.compile(r"(?<![^\W_])(red|green|blue|yellow|orange|purple|pink|brown|black|white|grey|gray|gold|silver|ginger)(?![^\W_])|أحمر|أخضر|أزرق|أصفر|أسود|أبيض", re.I)


def advice(kind: str, voice_type: str | None, steps: dict, labels, skeleton: dict | None, tags: list[str], boxes_above: int = 0) -> list[dict]:
    """What to know about this recipe. "ok" is good news, "warn" may spoil labels."""
    out = []
    say = lambda ok, title, text: out.append({"ok": ok, "title": title, "text": text})  # noqa: E731
    quote = lambda s: "“" + s + "”"  # noqa: E731
    if not steps:
        say(False, "Nothing is turned on", "Turn on at least one change to make copies.")
        return out
    if kind == "image":
        if "flip" in steps or "flipv" in steps:
            swap, order, alone = side_swaps(labels, skeleton)
            alone += [t for t in tags if other_side(t)]
            if alone:
                say(False, "Flipping can make labels wrong", f"{quote(alone[0])} depends on the side, and it has no partner to trade places with. Turn flipping off, or add {quote(other_side(alone[0]) or '')}.")
            elif swap or (order and order != sorted(order)):
                x = next((x.name for x in labels if x.id in swap), None) or next(n for n in skeleton["points"] if other_side(n))
                say(True, "Left and right trade places", f"In flipped copies, {quote(x)} becomes {quote(other_side(x) or '')}, so the labels stay right.")
            else:
                say(True, "Flipping is safe here", "None of your labels depend on left or right. The app warns you if you add one that does, such as “left ear”.")
        if "flipv" in steps:
            say(False, "Upside-down copies", "Use this only for pictures that can be taken from any side, such as from above or through a microscope.")
        named = next((x.name for x in labels if COLOUR.search(x.name)), None) or next((t for t in tags if COLOUR.search(t)), None)
        if named and any(k in steps for k in ("hue", "grey", "colour")):
            say(False, "Changing colours can make labels wrong", f"{quote(named)} is named after a colour. Turn off the colour changes.")
        if steps.get("rotate", 0) > 20:
            say(True, "Boxes grow a little when turned", "A box always stays upright, so a strong turn leaves some background inside it.")
    else:
        if voice_type in ("health", "clip") and ("pitch" in steps or "speed" in steps):
            say(False, "Pitch and speed can make labels wrong", "They carry the voice quality and the feeling you are labelling. Turn them off unless your labels do not depend on them.")
        if voice_type == "health" and any(k in steps for k in ("noise", "echo", "phone", "gaps", "bands")):
            say(False, "These changes affect measurements", "Noise, echo and telephone quality change jitter, shimmer and tone to noise. Do not compare measurements from the copies with the originals.")
        if boxes_above and "phone" in steps:
            say(False, "Telephone quality removes high sounds", f"{boxes_above} of your frequency boxes lie above 3.4 kHz. They are left out of those copies.")
        if not out:
            say(True, "These changes are safe here", "Words and speakers stay the same. When the speed changes, segments stretch with the sound.")
    return sorted(out, key=lambda a: a["ok"])


def jpeg(im: Image.Image, q: int = 80) -> bytes:
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    return b.getvalue()


def view(p: Picture) -> dict:
    """A small picture for the screen. Painted areas are sent as outlines."""
    out = []
    for a in p.anns:
        if a.kind == "mask":
            out += [{"kind": "poly", "label_id": a.label_id, "data": {"pts": o}} for o in shapes.outline_of("mask", a.data)]
        elif a.kind != "tag":
            out.append({"kind": a.kind, "label_id": a.label_id, "data": a.data})
    return {"w": p.im.width, "h": p.im.height, "anns": out}


def plain(**kw) -> SimpleNamespace:
    return SimpleNamespace(**kw)
