"""Sound for the timeline: an exact playing copy, the wave, and the spectrogram."""
import io
import os
import struct
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

import av
import numpy as np
from PIL import Image

from . import media
from .models import Item

COPY_BYTES = 240 * 1024 * 1024  # a longer recording gets a lower sample rate, so its copy still fits
CACHE_BYTES = 6 * 1024**3
HEAD = 44
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def copy_path(item: Item) -> Path:
    return media.project_dir(item.project_id, "cache") / (item.key.split(".")[0] + ".wav")


def head(rate: int, ch: int, size: int) -> bytes:
    return b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ch * 2, ch * 2, 16) + b"data" + struct.pack("<I", size)


def ready(item: Item) -> Path:
    """The recording as a plain WAV. Playing it, drawing it and measuring it all use the same samples, so times always agree."""
    dest = copy_path(item)
    if dest.exists():
        return dest
    with _lock(item.key):
        if dest.exists():
            return dest
        ch = 2 if (item.channels or 1) == 2 else 1
        rate = min(item.rate or 16000, 192_000)
        while (item.duration or 0) * rate * ch * 2 > COPY_BYTES and rate > 8000:
            rate = max(8000, rate // 2)
        tmp = dest.with_suffix(f".{uuid.uuid4().hex}.tmp")
        size = 0
        try:
            with av.open(str(media.file_path(item))) as box, tmp.open("wb") as out:
                out.write(bytes(HEAD))
                rs = av.AudioResampler(format="s16", layout="stereo" if ch == 2 else "mono", rate=rate)
                for frame in box.decode(box.streams.audio[0]):
                    frame.pts = None
                    for f in rs.resample(frame):
                        size += out.write(f.to_ndarray().tobytes())
                for f in rs.resample(None):
                    size += out.write(f.to_ndarray().tobytes())
                out.seek(0)
                out.write(head(rate, ch, size))
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        _prune(dest)
    return dest


def _prune(keep: Path) -> None:
    """Playing copies can always be made again, so the oldest go first when they take too much room."""
    files = sorted((f for f in media.config.PROJECTS_DIR.glob("*/cache/*.wav") if f != keep), key=lambda f: f.stat().st_mtime)
    total = sum(f.stat().st_size for f in files) + keep.stat().st_size
    for f in files:
        if total <= CACHE_BYTES:
            break
        total -= f.stat().st_size
        try:
            f.unlink()
        except OSError:
            pass  # being played right now


class Sound:
    """Reads any part of the playing copy."""

    def __init__(self, item: Item):
        self.path = ready(item)
        with self.path.open("rb") as f:
            h = f.read(HEAD)
        self.ch, self.rate = struct.unpack("<HI", h[22:28])
        self.n = (self.path.stat().st_size - HEAD) // (2 * self.ch)
        self.seconds = self.n / self.rate

    def read(self, start: int, stop: int, ch: int | None = None) -> np.ndarray:
        """Samples from -1 to 1, one channel. Parts outside the recording are silent."""
        a, b = max(0, start), min(self.n, stop)
        out = np.zeros(max(0, stop - start), np.float32)
        if b > a:
            x = np.fromfile(self.path, "<i2", (b - a) * self.ch, offset=HEAD + a * self.ch * 2).reshape(-1, self.ch)
            out[a - start : b - start] = (x[:, ch] if ch is not None and ch < self.ch else x.mean(1, dtype=np.float32)) / 32768
        return out

    def part(self, a: float, b: float, ch: int | None = None) -> np.ndarray:
        return self.read(round(a * self.rate), round(b * self.rate), ch)


class Loose:
    """A recording that is not in the library, such as an augmented copy."""

    def __init__(self, path: Path):
        self.x, self.rate = media.decode_audio(path, mono=False)
        self.seconds = self.x.shape[1] / self.rate

    def part(self, a: float, b: float, ch: int | None = None) -> np.ndarray:
        x = self.x[:, max(0, round(a * self.rate)) : round(b * self.rate)]
        return x[ch] if ch is not None and ch < len(x) else x.mean(0)


def wave(s: Sound, ch: int | None) -> tuple[bytes, float, float]:
    """Lowest and highest value of every short slice, as signed bytes; slices per second; the loudest sample."""
    step = max(1, round(s.rate / min(200, 1_500_000 / max(s.seconds, 1))))
    lo, hi = [], []
    block = step * max(1, 4_000_000 // step)
    for start in range(0, s.n, block):
        x = s.read(start, min(s.n, start + block), ch)
        if len(x) % step:
            x = np.concatenate([x, np.zeros(step - len(x) % step, np.float32)])
        x = x.reshape(-1, step)
        lo.append(x.min(1))
        hi.append(x.max(1))
    lo, hi = np.concatenate(lo), np.concatenate(hi)
    top = float(max(-lo.min(), hi.max(), 1e-4))
    d = np.stack([lo, hi], 1) / top * 127
    return np.round(d).astype(np.int8).tobytes(), s.rate / step, top


_ref: OrderedDict[tuple, float] = OrderedDict()


def power(s: Sound, starts: np.ndarray, size: int, ch: int | None) -> np.ndarray:
    """Power spectrum of windows that begin at the given samples."""
    a, b = int(starts.min()), int(starts.max()) + size
    win = np.hanning(size).astype(np.float32)
    if b - a <= 6_000_000:
        x = s.read(a, b, ch)
        frames = x[(starts - a)[:, None] + np.arange(size)]
    else:
        frames = np.stack([s.read(int(q), int(q) + size, ch) for q in starts])
    return (np.abs(np.fft.rfft(frames * win, axis=1)) ** 2).astype(np.float32)


def window(rate: int) -> int:
    return 2 ** int(np.ceil(np.log2(rate * 0.028)))


def loudest(s: Sound, ch: int | None) -> float:
    key = (str(s.path), ch)
    if key not in _ref:
        size = window(s.rate)
        p = power(s, np.linspace(0, max(0, s.n - size), 400).astype(np.int64), size, ch)
        _ref[key] = float(10 * np.log10(np.percentile(p.max(1), 98) + 1e-12))
        while len(_ref) > 500:
            _ref.popitem(last=False)
    return _ref[key]


def spectrogram(s: Sound, a: float, seconds: float, width: int, height: int, top: float, ch: int | None) -> bytes:
    """A grey picture: time runs right, pitch runs up from 0 to "top" Hz, brighter is louder."""
    size = window(s.rate)
    hop = seconds * s.rate / width
    k = int(min(4, max(1, np.ceil(hop / (size / 2)))))
    mid = (a * s.rate + (np.arange(width * k) + 0.5) * hop / k).astype(np.int64)
    p = power(s, mid - size // 2, size, ch).reshape(width, k, -1).mean(1)
    edges = np.linspace(0, top, height + 1) / (s.rate / size)
    if edges[1] >= 1.5:
        i = np.minimum(edges.astype(int), p.shape[1] - 1)
        g = np.add.reduceat(p, i[:-1], axis=1) / np.maximum(1, np.diff(i))
        g[:, i[:-1] >= p.shape[1] - 1] = 0
    else:
        m = (edges[:-1] + edges[1:]) / 2
        i = np.minimum(m.astype(int), p.shape[1] - 2)
        f = (m - i).clip(0, 1).astype(np.float32)
        g = p[:, i] * (1 - f) + p[:, i + 1] * f
        g[:, m > p.shape[1] - 1] = 0
    db = 10 * np.log10(g + 1e-12) - loudest(s, ch)
    im = ((db + 68) / 70 * 255).clip(0, 255).astype(np.uint8).T[::-1]
    out = io.BytesIO()
    Image.fromarray(im).save(out, "PNG", compress_level=1)
    return out.getvalue()
