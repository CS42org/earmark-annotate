"""Voice measurements: pitch, loudness, jitter, shimmer and tone to noise.

Written for this app from published descriptions of the methods. Pitch follows Boersma (1993), "Accurate short-term
analysis of the fundamental frequency and the harmonics-to-noise ratio of a sampled sound": a windowed autocorrelation,
divided by that of the window, then the cheapest path through the candidates. The defaults are the common ones, so
results can be compared with other tools. The numbers describe a recording. They are not a diagnosis.
"""
import json
import os
import uuid

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import fftconvolve, resample_poly

from . import media, sound
from .models import Item

LOW, HIGH = 75.0, 600.0
SILENCE, VOICING, OCTAVE, JUMP, CHANGE = 0.03, 0.45, 0.01, 0.35, 0.14
KEEP = 8  # pitch candidates kept for each moment
QUIET = 4e-10  # the usual zero of the decibel scale, squared


def _acf(frames: np.ndarray, rate: float, low: float, high: float) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Autocorrelation of windowed frames at four times the sample rate, divided by the window's own."""
    n = frames.shape[1]
    up, size = 4, 2 ** int(np.ceil(np.log2(n * 1.5)))
    t = (np.arange(n) + 0.5) / n
    x = (frames - frames.mean(1, keepdims=True)) * (0.5 - 0.5 * np.cos(2 * np.pi * t))
    p = np.abs(np.fft.rfft(x, size, axis=1)) ** 2
    p[:, -1] /= 2
    a, b = int(rate * up / high) - 2, int(np.ceil(rate * up / low)) + 2
    r = np.fft.irfft(p, size * up, axis=1)
    zero = r[:, :1] + 1e-30
    lag = np.arange(a, b + 1) / up / n
    w = (1 - lag) * (2 / 3 + np.cos(2 * np.pi * lag) / 3) + np.sin(2 * np.pi * lag) / (2 * np.pi)
    return r[:, a : b + 1] / zero / w, zero, a, up


def _candidates(x: np.ndarray, starts: np.ndarray, n: int, rate: float, low: float, high: float):
    """For every frame: the pitches it could have, how periodic each one is, and the frame's peak."""
    hz, rel, peak = [], [], []
    windows = sliding_window_view(x, n)
    for i in range(0, len(starts), 400):
        f = windows[starts[i : i + 400]]
        r, _, a, up = _acf(f, rate, low, high)
        peak.append(np.abs(f - f.mean(1, keepdims=True)).max(1))
        mid, left, right = r[:, 1:-1], r[:, :-2], r[:, 2:]
        top = (mid > left) & (mid >= right) & (mid > 0.5 * VOICING)
        bend = left - 2 * mid + right
        shift = np.where(top, 0.5 * (left - right) / np.where(bend == 0, -1, bend), 0)
        best = np.where(top, mid - 0.25 * (left - right) * shift, -1)
        best = np.where(best > 1, 1 / np.maximum(best, 1), best)
        f0 = rate * up / (np.arange(a + 1, a + 1 + mid.shape[1]) + shift)
        best = np.where((f0 >= low) & (f0 <= high), best, -1)
        score = np.where(best > 0, best + OCTAVE * np.log2(f0 / low), -1)
        k = np.argsort(-score, axis=1)[:, :KEEP]
        hz.append(np.take_along_axis(f0, k, 1))
        rel.append(np.take_along_axis(best, k, 1))
    return np.concatenate(hz), np.concatenate(rel), np.concatenate(peak)


def _path(hz: np.ndarray, rel: np.ndarray, peak: np.ndarray, whole: float, low: float, step: float):
    """The cheapest way through the candidates. The last choice for every frame is "no voice"."""
    n, k = hz.shape
    score = np.full((n, k + 1), -1e9)
    ok = rel > 0
    score[:, :k][ok] = rel[ok] + OCTAVE * np.log2(hz[ok] / low)
    score[:, k] = VOICING + np.maximum(0, 2 - (peak / max(whole, 1e-12)) / (SILENCE / (1 + VOICING)))
    scale = 0.01 / step
    logs = np.log2(np.where(ok, hz, 1.0))
    back = np.zeros((n, k + 1), np.int16)
    best = score[0].copy()
    cost = np.full((k + 1, k + 1), CHANGE * scale)
    cost[k, k] = 0
    for i in range(1, n):
        cost[:k, :k] = JUMP * scale * np.abs(logs[i - 1][:, None] - logs[i][None])
        total = best[:, None] - cost
        back[i] = total.argmax(0)
        best = total[back[i], np.arange(k + 1)] + score[i]
    j = int(best.argmax())
    pitch, strength = np.full(n, np.nan), np.full(n, np.nan)
    for i in range(n - 1, -1, -1):
        if j < k:
            pitch[i], strength[i] = hz[i, j], rel[i, j]
        j = int(back[i, j])
    return pitch, strength


def track(x: np.ndarray, rate: float, low: float = LOW, high: float = HIGH, step: float = 0.01):
    """Times, pitch (NaN where there is no voice) and how periodic each moment is."""
    n = int(round(3 / low * rate)) // 2 * 2
    if len(x) < n:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    count = int((len(x) - n) / rate / step) + 1
    first = (len(x) / rate - (count - 1) * step) / 2
    times = first + np.arange(count) * step
    starts = np.clip(np.round(times * rate).astype(int) - n // 2, 0, len(x) - n)
    hz, rel, peak = _candidates(x, starts, n, rate, low, high)
    return times, *_path(hz, rel, peak, float(np.abs(x - x.mean()).max()), low, step)


def loudness(x: np.ndarray, rate: float, times: np.ndarray, low: float = LOW) -> np.ndarray:
    """Decibels at the given times, smoothed so that single voice periods do not show."""
    half = int(3.2 / low * rate)
    w = np.kaiser(2 * half + 1, 20.24)
    w /= w.sum()
    pad = np.pad(x.astype(np.float64), half, mode="reflect") if len(x) > half else np.pad(x.astype(np.float64), half)
    m, p = fftconvolve(pad, w, "valid"), fftconvolve(pad * pad, w, "valid")
    i = np.clip(np.round(times * rate).astype(int), 0, len(x) - 1)
    return 10 * np.log10(np.maximum(p[i] - m[i] ** 2, 1e-12) / QUIET)


# ---- single voice periods
def _match(x: np.ndarray, at: float, f0: float, rate: float, a: float, b: float) -> tuple[float, float, float]:
    """The moment between a and b where the wave looks most like the wave around "at"."""
    half = 0.5 / f0
    i = int(round((at - half) * rate))
    n = max(2, int(round(2 * half * rate)))
    lo, hi = int(np.floor((a - half) * rate)), int(np.ceil((b - half) * rate))
    lo, hi = max(0, lo), min(len(x) - n - 1, hi)
    if i < 0 or i + n > len(x) or hi - lo < 2:
        return at, -1, 0
    me = x[i : i + n]
    w = sliding_window_view(x[lo : hi + n + 1], n)
    r = (w @ me) / (np.sqrt((w * w).sum(1) * (me @ me)) + 1e-30)
    k = int(r[1:-1].argmax()) + 1 if len(r) > 2 else int(r.argmax())
    s, top = 0.0, float(r[k])
    if 0 < k < len(r) - 1 and r[k] >= r[k - 1] and r[k] >= r[k + 1]:
        bend = r[k - 1] - 2 * r[k] + r[k + 1]
        if bend < 0:
            s = 0.5 * float(r[k - 1] - r[k + 1]) / float(bend)
            top -= 0.25 * float(r[k - 1] - r[k + 1]) * s
    return at + (lo + k + s - i) / rate, top, float(np.abs(w[k]).max())


def pulses(x: np.ndarray, rate: float, times: np.ndarray, pitch: np.ndarray) -> np.ndarray:
    """One moment in every voice period, found by following the shape of the wave from period to period."""
    x = x.astype(np.float64)
    whole = float(np.abs(x).max()) or 1.0
    voiced = ~np.isnan(pitch)
    edge = np.flatnonzero(np.diff(np.concatenate([[False], voiced, [False]]).astype(int)))
    step = times[1] - times[0] if len(times) > 1 else 0.01
    out: list[float] = []
    for i, j in zip(edge[::2], edge[1::2]):
        left, right = times[i] - step / 2, times[j - 1] + step / 2
        f_at = lambda t, i=i, j=j: float(np.interp(t, times[i:j], pitch[i:j]))  # noqa: E731
        mid = (left + right) / 2
        half = 0.5 / f_at(mid)
        a, b = max(0, int((mid - half) * rate)), min(len(x), int((mid + half) * rate) + 1)
        if b - a < 3:
            continue
        start = (a + int(np.abs(x[a:b] - x[a:b].mean()).argmax())) / rate
        found = [start]
        for way in (-1, 1):
            t = start
            while True:
                f0 = f_at(t)
                near, far = t + way * 0.8 / f0, t + way * 1.25 / f0
                new, r, peak = _match(x, t, f0, rate, min(near, far), max(near, far))
                if r < 0:
                    new = t + way / f0
                if new < left or new > right:
                    if r > 0.7 and peak > 0.023 * whole and 0 <= new <= len(x) / rate:
                        found.append(new)
                    break
                if r > 0.3 and peak > 0.01 * whole:
                    found.append(new)
                t = new
        out += found
    t = np.unique(np.round(out, 9))
    return t[np.concatenate([[True], np.diff(t) > 0.0004])] if len(t) else t


def _pairs(p: np.ndarray) -> np.ndarray:
    """Which neighbouring periods are both real and not an octave slip."""
    ok = (p >= 0.0001) & (p <= 0.02)
    return ok[:-1] & ok[1:] & (np.maximum(p[:-1], p[1:]) <= 1.3 * np.minimum(p[:-1], p[1:]))


def wobble(x: np.ndarray, rate: float, t: np.ndarray) -> tuple[float | None, float | None]:
    """Jitter and shimmer (local), in per cent."""
    if len(t) < 4:
        return None, None
    p = np.diff(t)
    good = _pairs(p)
    if good.sum() < 2:
        return None, None
    used = np.zeros(len(p), bool)
    used[:-1] |= good
    used[1:] |= good
    jitter = np.abs(np.diff(p))[good].mean() / p[used].mean()
    x = x.astype(np.float64)
    amp = np.full(len(t), np.nan)
    for i in np.flatnonzero(good) + 1:
        l, r = 0.2 * p[i - 1], 0.2 * p[i]
        a, b = max(0, int(np.ceil((t[i] - l) * rate))), min(len(x), int((t[i] + r) * rate) + 1)
        d = np.arange(a, b) / rate - t[i]
        w = 0.5 + 0.5 * np.cos(np.pi * d / np.where(d < 0, l, r))
        if w.sum() > 0:
            amp[i] = np.sqrt((x[a:b] ** 2 * w).sum() / w.sum())
    q, s = amp[:-1], amp[1:]
    both = ~np.isnan(q) & ~np.isnan(s) & (p >= 0.0001) & (p <= 0.02)
    both[both] = np.maximum(q[both], s[both]) <= 1.6 * np.minimum(q[both], s[both])
    shimmer = np.abs(q - s)[both].mean() / np.nanmean(amp) if both.sum() >= 2 else None
    return float(100 * jitter), None if shimmer is None else float(100 * shimmer)


def part(x: np.ndarray, rate: float, low: float = LOW, high: float = HIGH) -> dict:
    """Every measurement for one part of a recording. None means it cannot be measured here."""
    out = dict.fromkeys(("pitch", "low", "high", "loud", "jitter", "shimmer", "hnr", "voiced"))
    if len(x) < 0.01 * rate:
        return out
    out["loud"] = round(float(10 * np.log10(max(np.mean(x.astype(np.float64) ** 2), 1e-12) / QUIET)), 1)
    times, pitch, rel = track(x, rate, low, high)
    v = ~np.isnan(pitch)
    out["voiced"] = round(float(v.mean() * 100)) if len(v) else None
    if v.sum() < 3:
        return out
    r = np.clip(rel[v], 1e-6, 1 - 1e-6)
    j, s = wobble(x, rate, pulses(x, rate, times, pitch))
    out |= {"pitch": round(float(pitch[v].mean()), 1), "low": round(float(pitch[v].min()), 1), "high": round(float(pitch[v].max()), 1), "hnr": round(float((10 * np.log10(r / (1 - r))).mean()), 1),
            "jitter": None if j is None else round(j, 3), "shimmer": None if s is None else round(s, 2)}
    return out


LONGEST = 60.0  # a longer part is measured in its middle minute


def measure(s: sound.Sound, a: float, b: float, ch: int | None, low: float = LOW, high: float = HIGH) -> dict:
    if b - a > LONGEST:
        m = (a + b) / 2
        a, b = m - LONGEST / 2, m + LONGEST / 2
    return part(s.part(max(0, a), min(s.seconds, b), ch), s.rate, low, high)


def curves(item: Item, s: sound.Sound, ch: int | None, low: float, high: float) -> dict:
    """Pitch and loudness over the whole recording, kept on disk because long ones take a while."""
    keep = media.project_dir(item.project_id, "cache") / f"{item.key.split('.')[0]}.curves-{ch}-{low:g}-{high:g}.json"
    if keep.exists():
        return json.loads(keep.read_text())
    step = 0.01 * max(1, int(np.ceil(s.seconds / 1800)))
    down = max(1, int(s.rate // 16000))
    rate = s.rate / down
    count = max(1, int(s.seconds / step))
    pitch, loud = np.full(count, np.nan), np.full(count, -300.0)
    size, pad = int(60 / step), 0.25
    for i in range(0, count, size):
        j = min(count, i + size)
        a, b = max(0.0, i * step - pad), min(s.seconds, j * step + pad)
        x = s.part(a, b, ch)
        if down > 1:
            x = resample_poly(x, 1, down).astype(np.float32)
        at = (np.arange(i, j) + 0.5) * step
        loud[i:j] = loudness(x, rate, at - a, low)
        t, p, _ = track(x, rate, low, high, step)
        if len(t):
            k = np.clip(np.round((at - a - t[0]) / step).astype(int), 0, len(t) - 1)
            pitch[i:j] = np.where(np.abs(t[k] - (at - a)) <= step, p[k], np.nan)
    out = {"step": step, "pitch": [None if np.isnan(v) else round(float(v), 1) for v in pitch], "loud": [round(float(v), 1) for v in loud]}
    tmp = keep.with_suffix(f".{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":")))
    os.replace(tmp, keep)
    return out
