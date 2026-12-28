"""The sample projects behind "Try a sample project". Pictures are drawn for this app; sounds are made here."""
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import lfilter
from sqlalchemy.orm import Session

from . import media
from .models import Group, Label, Project, User

RATE = 16000
VOWELS = {"a": (800, 1200, 2500), "e": (450, 1900, 2550), "i": (300, 2300, 3000), "o": (480, 850, 2450), "u": (330, 800, 2300)}


def vowel(kind: str, seconds: float, pitch: float, seed: int = 0) -> np.ndarray:
    """A simple sung vowel: a buzzing source shaped by three resonances."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    rng = np.random.default_rng(seed)
    f = pitch * (1 + 0.03 * np.sin(2 * np.pi * 4.5 * t) + 0.08 * np.linspace(1, -1, n))
    phase = np.cumsum(f) / RATE
    x = (phase % 1) * 2 - 1 + rng.normal(0, 0.03, n)
    for hz, width in zip(VOWELS[kind], (90, 110, 160)):
        r = np.exp(-np.pi * width / RATE)
        x = lfilter([1 - r], [1, -2 * r * np.cos(2 * np.pi * hz / RATE), r * r], x)
    x *= np.minimum(1, np.minimum(t, seconds - t) / 0.03).clip(0)
    return x / (np.abs(x).max() + 1e-9)


def held(kind: str, seconds: float, pitch: float, jitter: float, shimmer: float, breath: float, seed: int, to: float | None = None) -> np.ndarray:
    """A held vowel built from single voice periods, so how much it wobbles is known."""
    n, rng, t = int(seconds * RATE), np.random.default_rng(seed), 0.01
    x = np.zeros(n)
    while t < seconds - 0.02:
        f = pitch * ((to or pitch) / pitch) ** (t / seconds) * (1 + 0.012 * np.sin(2 * np.pi * 5 * t))
        i, part = divmod(t * RATE, 1)
        a = 1 + rng.normal(0, shimmer)
        x[int(i)] += a * (1 - part)
        x[int(i) + 1] += a * part
        t += (1 + rng.normal(0, jitter)) / f
    x += rng.normal(0, breath, n)
    for hz, width in zip(VOWELS[kind], (90, 110, 160)):
        r = np.exp(-np.pi * width / RATE)
        x = lfilter([1 - r], [1, -2 * r * np.cos(2 * np.pi * hz / RATE), r * r], x)
    t = np.arange(n) / RATE
    x *= np.minimum(1, np.minimum(t, seconds - t) / 0.06).clip(0)
    return x / (np.abs(x).max() + 1e-9)


def hoot(seconds: float, pitch: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    f = pitch * (1 + 0.06 * np.sin(np.pi * t / seconds))
    ph = 2 * np.pi * np.cumsum(f) / RATE
    return (np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.08 * np.sin(3 * ph)) * np.sin(np.pi * t / seconds) ** 0.6


def quiet(seconds: float, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).normal(0, 0.002, int(seconds * RATE))


def talk(turns: list[tuple[str, float]], seed: int) -> np.ndarray:
    parts = [quiet(0.4, seed)]
    for i, (word, pitch) in enumerate(turns):
        for j, v in enumerate(word):
            parts += [0.55 * vowel(v, 0.16 + 0.03 * ((i + j) % 3), pitch * (1 + 0.05 * ((j % 3) - 1)), seed + i * 9 + j), quiet(0.025, seed + j)]
        parts.append(quiet(0.45, seed + i))
    x = np.concatenate(parts)
    return x + quiet(len(x) / RATE, seed + 99)[: len(x)]


def make(db: Session, me: User, kind: str, voice_type: str = "speech") -> Project:
    health = kind == "voice" and voice_type == "health"
    p = Project(name="Garden visitors (sample)" if kind == "image" else "Voice check (sample)" if health else "Night talk (sample)", kind=kind, voice_type=voice_type if kind == "voice" else None, created_by=me.id)
    names = [("Cat", "#3B8EEA"), ("Owl", "#8E4EC6"), ("Moon", "#F5A524")] if kind == "image" else [("Speaker A", "#3B8EEA"), ("Speaker B", "#F5A524"), ("Owl", "#8E4EC6")]
    if health:
        names = [("Held vowel", "#3B8EEA"), ("Glide", "#F5A524"), ("Speech", "#12A594")]
    p.labels = [Label(name=n, color=c, position=i) for i, (n, c) in enumerate(names)]
    g = Group(name="Garden" if kind == "image" else "Visit 1" if health else "Evening", position=0)
    p.groups = [g]
    db.add(p)
    db.flush()
    if kind == "image":
        files = [(f, f.name.replace("_", " ")) for f in sorted((Path(__file__).parent / "sample").glob("*.jpg"))]
        items = [media.add_file(db, p, f, n, "", None) for f, n in files]
    else:
        lo, hi = 115.0, 205.0
        clips = {
            "talk 01.wav": talk([("aeoia", lo), ("uai", hi), ("eoaei", lo), ("iouae", hi)], 1),
            "talk 02.wav": talk([("oae", hi), ("aiueoa", lo), ("eio", hi)], 2),
            "owl and talk.wav": np.concatenate([talk([("aeiou", lo)], 3), 0.5 * hoot(0.5, 390), quiet(0.2, 4), 0.55 * hoot(0.9, 360), talk([("uoiea", hi)], 5)]),
        }
        if health:
            clips = {n: np.concatenate([quiet(0.4, 1), x, quiet(0.4, 2)]) for n, x in {
                "held a.wav": 0.6 * held("a", 3, 196, 0.006, 0.04, 0.004, 1), "held a, rough.wav": 0.6 * held("a", 3, 188, 0.024, 0.12, 0.05, 2),
                "glide and talk.wav": np.concatenate([0.6 * held("i", 2, 150, 0.006, 0.04, 0.004, 3, 320), talk([("aeoia", hi)], 4)])}.items()}
        items = []
        with tempfile.TemporaryDirectory() as d:
            for n, x in clips.items():
                f = Path(d) / n
                sf.write(f, np.clip(x, -1, 1), RATE, subtype="PCM_16")
                items.append(media.add_file(db, p, f, n, "", None))
    for i in items:
        i.group_id = g.id
    return p
