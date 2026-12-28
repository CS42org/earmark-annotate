"""Smart tools that run on this computer: Smart select (SAM 2.1), Smart split (silence) and transcription (Whisper).

Nothing here sends a file anywhere. The models are downloaded once, from fixed versions, and checked before use.
"""
import gc
import hashlib
import logging
import os
import shutil
import threading
import time
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage
from scipy.signal import resample_poly

from . import config, media, shapes, sound

log = logging.getLogger("apm")


@dataclass(frozen=True)
class Model:
    key: str
    use: str  # select, speech
    name: str
    what: str
    repo: str
    rev: str
    licence: str
    files: tuple[tuple[str, int, str], ...]  # path, bytes, sha256 ("" for small text files)

    @property
    def size(self) -> int:
        return sum(f[1] for f in self.files)

    @property
    def dir(self) -> Path:
        return config.MODELS_DIR / self.key

    @property
    def ready(self) -> bool:
        return all((p := self.dir / f.rsplit("/", 1)[-1]).is_file() and p.stat().st_size == n for f, n, _ in self.files)


MODELS = {m.key: m for m in (
    Model("sam2.1-small", "select", "Smart select", "Finds the edge of an object from one click. SAM 2.1 small, by Meta.", "onnx-community/sam2.1-hiera-small-ONNX", "e0218acf80c8609ba2c7e53ef9666927653193fa", "Apache 2.0", (
        ("onnx/vision_encoder.onnx", 467440, "aacf1f7137bb6fffcf6bf166abcfabe28f57a76059254f3fb611c4a64a208119"),
        ("onnx/vision_encoder.onnx_data", 162476288, "260fd1f0a34e72a3dc79a739e563b4facc0ba75504818b433a1f808e66637456"),
        ("onnx/prompt_encoder_mask_decoder.onnx", 213114, "079c59b261f723ff5c6a125e69b0170a957b21c58738c28d2b0394ecd0587d7f"),
        ("onnx/prompt_encoder_mask_decoder.onnx_data", 20958208, "f9e59a584ab8ced21fa812c211bc01084204db1c9e92a5ef4fb3a49972b4e864"))),
    Model("whisper-small", "speech", "Transcription, small", "Writes down what was said. Quick, and good for clear English. Whisper small, by OpenAI.", "Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120", "MIT", (
        ("model.bin", 483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
        ("config.json", 2370, "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
        ("tokenizer.json", 2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
        ("vocabulary.txt", 459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"))),
    Model("whisper-large-v3", "speech", "Transcription, large", "Slower, and much better for Arabic, accents and noisy recordings. Whisper large v3, by OpenAI.", "Systran/faster-whisper-large-v3", "edaa852ec7e145841d8ffdb056a99866b5f0a478", "MIT", (
        ("model.bin", 3087284237, "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1"),
        ("config.json", 2394, ""), ("preprocessor_config.json", 340, ""), ("tokenizer.json", 2480617, ""), ("vocabulary.json", 1068114, ""))),
)}


HUB = os.environ.get("APM_HUB", "https://huggingface.co")


class NotReady(Exception):
    """A smart tool whose model is not on this computer. The message is shown to the person."""


# ---------------------------------------------------------------- getting models
_load: dict[str, dict] = {}
_guard = threading.Lock()
stopping = threading.Event()


def listing() -> list[dict]:
    return [{"key": m.key, "use": m.use, "name": m.name, "what": m.what, "size": m.size, "licence": m.licence, "source": f"https://huggingface.co/{m.repo}", "ready": m.ready, **({} if m.ready else _load.get(m.key, {}))} for m in MODELS.values()]


def have(use: str) -> bool:
    return any(m.use == use and m.ready for m in MODELS.values())


def fetch(key: str) -> None:
    m = MODELS[key]
    with _guard:
        if m.ready or _load.get(key, {}).get("progress") is not None:
            return
        _load[key] = {"progress": 0.0, "error": None}
    threading.Thread(target=_fetch, args=(m,), daemon=True, name=f"get-{key}").start()


def _fetch(m: Model) -> None:
    got = 0
    try:
        if shutil.disk_usage(config.DATA_DIR).free < m.size + 2 * 1024**3:
            raise OSError("There is not enough free space.")
        m.dir.mkdir(parents=True, exist_ok=True)
        for f, size, sha in m.files:
            dest = m.dir / f.rsplit("/", 1)[-1]
            part, h, n = dest.with_name(dest.name + ".part"), hashlib.sha256(), 0
            req = urllib.request.Request(f"{HUB}/{m.repo}/resolve/{m.rev}/{f}", headers={"User-Agent": "annotation-app"})
            with urllib.request.urlopen(req, timeout=60) as r, part.open("wb") as out:
                while block := r.read(1 << 20):
                    if stopping.is_set() or _load[m.key].get("stop"):
                        raise InterruptedError
                    n += len(block)
                    if n > size:
                        break
                    out.write(block)
                    h.update(block)
                    _load[m.key]["progress"] = round((got + n) / m.size, 4)
            if n != size or sha and h.hexdigest() != sha:
                part.unlink(missing_ok=True)
                raise OSError("The download did not match the published file, so it was thrown away. Try again.")
            os.replace(part, dest)
            got += n
        _load.pop(m.key, None)
    except InterruptedError:
        _load.pop(m.key, None)
        drop(m.key)
    except Exception as e:  # noqa: BLE001
        log.warning("model %s: %s", m.key, e)
        _load[m.key] = {"progress": None, "error": str(e) if type(e) is OSError and e.args and isinstance(e.args[0], str) else "The model could not be downloaded. Check the internet connection and try again."}


def drop(key: str) -> None:
    m = MODELS[key]
    if key in _load and _load[key].get("progress") is not None:
        _load[key]["stop"] = True
        return
    rest(everything=True)
    gc.collect()
    for f, _, _ in m.files:
        for p in (m.dir / f.rsplit("/", 1)[-1], m.dir / (f.rsplit("/", 1)[-1] + ".part")):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                raise NotReady("This model is being used right now. Try again in a minute.") from None
    try:
        m.dir.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------- Smart select
_sam_lock, _hear_lock = threading.Lock(), threading.RLock()
_sam: list | None = None
_seen: OrderedDict[tuple, list] = OrderedDict()  # what the model saw in the last few pictures
_ear: dict = {}
_used = {"sam": 0.0, "ear": 0.0}
SIDE = 1024
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)


def _sessions() -> list:
    global _sam
    if _sam is None:
        m = MODELS["sam2.1-small"]
        if not m.ready:
            raise NotReady("Smart select is not set up yet. The owner can add it under Smart tools.")
        import onnxruntime as ort

        o = ort.SessionOptions()
        o.intra_op_num_threads = max(2, min(12, (os.cpu_count() or 4) // 2))
        o.log_severity_level = 3
        _sam = [ort.InferenceSession(str(m.dir / f), o, providers=["CPUExecutionProvider"]) for f in ("vision_encoder.onnx", "prompt_encoder_mask_decoder.onnx")]
    return _sam


def look(item) -> list:
    """The slow part, done once for each picture."""
    key = (item.project_id, item.sha)
    with _sam_lock:
        _used["sam"] = time.monotonic()
        if key not in _seen:
            eye = _sessions()[0]
            im = media.flatten(ImageOps.exif_transpose(media.open_image(media.file_path(item)))).resize((SIDE, SIDE), Image.Resampling.BILINEAR)
            x = ((np.asarray(im, np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1)[None]
            _seen[key] = eye.run(None, {"pixel_values": x})
            while len(_seen) > 12:
                _seen.popitem(last=False)
        _seen.move_to_end(key)
        return _seen[key]


def select(item, points: list[tuple[float, float, int]]) -> dict:
    """What is under the points, from the smallest reading of it to the largest: a button, a coat, a person.

    Points marked 0 are not part of it. "at" is the best guess, or None when nothing is there.
    """
    f = look(item)
    w, h = item.width, item.height
    at = np.array([[[[x / w * SIDE, y / h * SIDE] for x, y, _ in points]]], np.float32)
    with _sam_lock:
        iou, masks, there = _sessions()[1].run(None, {"input_points": at, "input_labels": np.array([[[v for _, _, v in points]]], np.int64), "input_boxes": np.zeros((1, 0, 4), np.float32), **{f"image_embeddings.{i}": v for i, v in enumerate(f)}})
    if there.ravel()[0] < 0:
        return {"sizes": [], "at": None}
    n = masks.shape[-1]
    spots = [(min(n - 1, max(0, int(y / h * n))), min(n - 1, max(0, int(x / w * n))), v) for x, y, v in points]
    found = []
    for k in range(masks.shape[2]):
        q = tidy(masks[0, 0, k].astype(np.float32), spots)
        m = q > 0
        if not m.any():
            continue
        right = sum(bool(m[y, x]) == bool(v) for y, x, v in spots)
        steady = (q > 1).sum() / max(1, (q > -1).sum())
        found.append({"q": q, "m": m, "right": right, "score": float(iou[0, 0, k]), "steady": steady, "area": int(m.sum())})
    found.sort(key=lambda o: (-o["right"], -o["score"]))
    keep: list[dict] = []
    for o in found:
        if not any((o["m"] & x["m"]).sum() / (o["m"] | x["m"]).sum() > 0.92 for x in keep):
            keep.append(o)
    if not keep:
        return {"sizes": [], "at": None}
    best = guess(keep)
    keep.sort(key=lambda o: o["area"])
    out = []
    for o in keep:
        d = shapes.pack(np.asarray(Image.fromarray(o["q"], "F").resize((w, h), Image.Resampling.BILINEAR)) > 0)
        if d:
            out.append((o is best, d))
    return {"sizes": [d for _, d in out], "at": next((i for i, (b, _) in enumerate(out) if b), 0 if out else None)}


def guess(found: list[dict]) -> dict:
    """The reading a person most likely means, from readings sorted with the surest first.

    People mostly mean the whole object. So a larger one with a steady edge wins when it is nearly as sure,
    or when the model is not sure of any (common in the middle of a flower, where it would mark a speck).
    """
    best = sure = found[0]
    for o in found[1:]:
        if o["right"] == best["right"] and o["area"] > best["area"] and o["steady"] > 0.85 and (o["score"] > sure["score"] - 0.12 or sure["score"] < 0.8):
            best = o
    return best


def tidy(q: np.ndarray, spots: list) -> np.ndarray:
    """Drops specks and pinholes, which are never what a person meant. Works on the model's own small picture, so large photos stay quick."""
    m = q > 0
    parts, n = ndimage.label(m)
    if not n:
        return q
    size = np.bincount(parts.ravel())
    keep = size >= size[1:].max() * 0.05
    for y, x, v in spots:
        if v and parts[y, x]:
            keep[parts[y, x]] = True
    keep[0] = True
    q = np.where(keep[parts], q, -np.abs(q) - 0.01)
    holes, n = ndimage.label(~m)
    if n > 1:
        size = np.bincount(holes.ravel())
        small = size < max(m.sum() * 0.004, 2)
        small[np.unique(np.concatenate([holes[0], holes[-1], holes[:, 0], holes[:, -1]]))] = False
        small[0] = False
        for y, x, v in spots:
            if not v:
                small[holes[y, x]] = False
        q = np.where(small[holes], np.abs(q) + 0.01, q)
    return q.astype(np.float32)


# ---------------------------------------------------------------- Smart split
def split(s: "sound.Sound", ch: int | None, gap: float = 0.35, quiet: float = 0.5, least: float = 0.08) -> list[dict]:
    """The parts with sound in them, found from the silences between. "quiet" from 0 to 1: how much soft sound counts."""
    step = 0.01
    n = max(1, int(round(step * s.rate)))
    count = s.n // n
    if count < 3:
        return []
    level = np.empty(count, np.float32)
    for i in range(0, count, 6000):
        j = min(count, i + 6000)
        x = s.read(i * n, j * n, ch).reshape(j - i, n)
        level[i:j] = 10 * np.log10(np.mean((x - x.mean(1, keepdims=True)) ** 2, axis=1) + 1e-10)
    level = ndimage.uniform_filter1d(level, 3)
    floor, top = np.percentile(level, 10), np.percentile(level, 99)
    if top - floor < 8:  # the same loudness all the way through
        return [{"a": 0.0, "b": round(s.seconds, 3)}] if top > -55 else []
    on = floor + (top - floor) * (0.62 - 0.44 * quiet)
    low = floor + (on - floor) * 0.55
    loud = level > on
    wide, k = ndimage.label(level > low)  # each part grows out to where its sound fades
    has = np.zeros(k + 1, bool)
    has[np.unique(wide[loud])] = True
    has[0] = False
    e = np.flatnonzero(np.diff(np.concatenate([[False], has[wide], [False]]).astype(int)))
    out: list[list[float]] = []
    for a, b in zip(e[::2] * step, e[1::2] * step):
        if out and a - out[-1][1] < gap:
            out[-1][1] = b
        else:
            out.append([a, b])
    out = [p for p in out if p[1] - p[0] >= least]
    pad = min(0.03, gap / 3)
    return [{"a": round(max(0.0, a - pad), 3), "b": round(min(s.seconds, b + pad), 3)} for a, b in out]


# ---------------------------------------------------------------- transcription
def _whisper():
    m = next((MODELS[k] for k in ("whisper-large-v3", "whisper-small") if MODELS[k].ready), None)
    if not m:
        raise NotReady("Transcription is not set up yet. The owner can add it under Smart tools.")
    if _ear.get("key") != m.key:
        _ear.clear()
        import ctranslate2
        from faster_whisper import WhisperModel

        tries = [("cpu", "int8")]
        try:
            if ctranslate2.get_cuda_device_count() and os.environ.get("APM_GPU", "1") != "0":
                tries.insert(0, ("cuda", "int8_float16"))
        except Exception:  # noqa: BLE001, S110  no usable graphics card
            pass
        for device, kind in tries:
            try:
                ear = WhisperModel(str(m.dir), device=device, compute_type=kind, cpu_threads=max(2, min(8, (os.cpu_count() or 4) // 2)), local_files_only=True)
                list(ear.transcribe(np.zeros(16000, np.float32), language="en", beam_size=1)[0])  # a missing graphics library only shows up on first use
                _ear.update(key=m.key, model=ear, device=device)
                break
            except Exception as e:  # noqa: BLE001
                log.warning("whisper on %s: %s", device, e)
        else:
            raise NotReady(f"The transcription model could not be started on {config.HERE}.")
    return _ear["model"]


def transcribe(s: "sound.Sound", a: float, b: float, ch: int | None, language: str | None) -> dict:
    """What was said between two moments."""
    x = s.part(a, b, ch)
    if s.rate != 16000:
        g = np.gcd(s.rate, 16000)
        x = resample_poly(x, 16000 // g, s.rate // g).astype(np.float32)
    if len(x) < 1600 or np.sqrt(np.mean(x**2)) < 3e-4:
        return {"text": "", "language": language, "sure": 0.0}
    x = np.pad(x, (3200, 3200))
    with _hear_lock:
        _used["ear"] = time.monotonic()
        parts, info = _whisper().transcribe(x, language=language, beam_size=5, condition_on_previous_text=False, vad_filter=False, temperature=[0.0, 0.2, 0.4])
        parts = list(parts)
        _used["ear"] = time.monotonic()
    good = [p for p in parts if not (p.no_speech_prob > 0.6 and p.avg_logprob < -1) and p.compression_ratio < 2.6]
    sure = float(np.exp(np.mean([p.avg_logprob for p in good]))) if good else 0.0
    return {"text": " ".join(p.text.strip() for p in good).strip(), "language": info.language, "sure": round(sure, 2)}


def rest(everything: bool = False) -> None:
    """Gives memory back when a model has not been used for ten minutes."""
    global _sam
    now = time.monotonic()
    if everything or now - _used["sam"] > 600:
        with _sam_lock:
            _sam = None
            _seen.clear()
    if everything or now - _used["ear"] > 600:
        with _hear_lock:
            _ear.clear()


def _tidy_up() -> None:
    while not stopping.wait(120):
        rest()


def start() -> None:
    stopping.clear()
    threading.Thread(target=_tidy_up, daemon=True, name="smart-rest").start()


def stop() -> None:
    stopping.set()
