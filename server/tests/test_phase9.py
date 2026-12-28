"""Trying to break the app: nonsense in every field of every address. Nothing may crash, and a refusal must say something useful."""
import copy
import io
import json
import logging
import os
import random
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.request
import zipfile
import zlib
from pathlib import Path

import numpy as np
import pytest
from conftest import PW, Api, make, png, send, wav
from PIL import Image

from apm import formats

SERVER = Path(__file__).parents[1]
NASTY = [None, "", " ", "x" * 30_000, "a\x00b", "\ud800", "😀" * 60, "<img src=x onerror=alert(1)>", "../../../etc/passwd", "'; DROP TABLE items; --", "\u202eabc", "\n\n",
         -1, 0, 1, 2**31, 2**63, 2**70, 10**400, 1e308, -1e308, 0.5, float("nan"), float("inf"), float("-inf"), True, False, [], {}, [[]], [None], [2**70], ["x"], {"a": {"b": 1}}]
IDS = ["0", "-1", "999999", str(2**31), str(2**63), str(2**70), "9" * 400, "abc", "1.5", "%00", "null", "1%20OR%201=1", "%F0%9F%98%80", "NaN"]
QUERY = ["", "abc", "-1", "0", "1e999", "nan", "inf", "-inf", str(2**31), str(2**63), str(2**70), "9" * 400, "%00", "%ED%A0%80", "x" * 3000, "%25%27%22", "true", "1.5"]
BODIES = [b"", b"{", b"null", b"[]", b'"x"', b"1", b"{}", b"\xff\xfe\x00", b"[" * 100_000, b'{"a":' * 50_000, b'{"\\ud800": 1}', b"NaN"]
BAD_WORDS = re.compile(r"traceback|exception|sqlite|psycopg|sqlalchemy|pydantic|errno|\bNone\b|NoneType|undefined|\.py\b|[A-Za-z]:\\|\{|value_error", re.I)


def world():
    """An owner with one of everything."""
    me = Api(raise_server_exceptions=False)
    me.post("/auth/setup", json={"name": "Sara", "password": PW})
    who = me.post("/people", json={"name": "Lina", "role": "annotator", "password": PW})["id"]
    p = make(me)
    v = make(me, "voice", files={"a/one.wav": wav(), "a/two.wav": wav(channels=2)}, name="Talk", voice_type="speech")
    labels = [me.put(f"/projects/{x['id']}/labels", json=[{"name": "Cat", "color": "#3B8EEA"}, {"name": "Owl", "color": "#8E4EC6"}]) and me.get(f"/projects/{x['id']}")["labels"] for x in (p, v)]
    i, s = me.get(f"/projects/{p['id']}/order"), me.get(f"/projects/{v['id']}/order")
    box = {"uid": "box00001", "kind": "box", "label_id": labels[0][0]["id"], "data": {"x": 1, "y": 2, "w": 20, "h": 10}}
    part = {"uid": "part0001", "kind": "seg", "label_id": labels[1][0]["id"], "data": {"a": 0.1, "b": 0.6}, "text": "hello"}
    me.put(f"/items/{i[0]}/labels", json={"rev": 0, "anns": [box]})
    me.put(f"/items/{s[0]}/labels", json={"rev": 0, "anns": [part]})
    c = me.post(f"/items/{i[0]}/comments", json={"text": "Hi", "x": 3, "y": 4})
    return me, {"uid": who, "pid": p["id"], "vpid": v["id"], "gid": p["groups"][0]["id"], "iid": i[0], "sid": s[0], "cid": c["id"], "label": labels[0][0]["id"], "vlabel": labels[1][0]["id"], "box": box, "part": part}


def calls(w):
    """Every address, with a request that would work. Reads first."""
    pid, vpid, iid, sid = w["pid"], w["vpid"], w["iid"], w["sid"]
    get = [("/auth/state", {}), ("/people", {}), ("/projects", {}), (f"/projects/{pid}", {}), (f"/projects/{pid}/team", {}),
           (f"/projects/{pid}/items", {"group": w["gid"], "status": "todo", "q": "m", "label": w["label"], "mine": "false", "offset": 0, "limit": 10}), (f"/projects/{pid}/order", {"group": w["gid"], "status": "todo", "q": "m", "label": w["label"], "mine": "false"}),
           (f"/items/{iid}", {}), (f"/items/{iid}/file", {}), (f"/items/{iid}/thumb", {}), (f"/items/{iid}/work", {"turn": 1, "looking": "false"}), (f"/projects/{pid}/review", {}), (f"/projects/{pid}/tags", {}), (f"/projects/{pid}/agreement", {}),
           (f"/projects/{pid}/split", {}), (f"/projects/{pid}/checks", {}), (f"/projects/{pid}/export", {"format": "coco", "only": "all", "files": "false", "split": "false"}), (f"/projects/{vpid}/export", {"format": "json", "only": "all"}),
           (f"/items/{sid}/sound", {}), (f"/items/{sid}/wave", {"ch": 0}), (f"/items/{sid}/samples", {"a": 0, "b": 0.5, "ch": 0}), (f"/items/{sid}/spectrogram", {"a": 0, "d": 1, "top": 8000, "w": 64, "h": 64, "ch": 0}), (f"/items/{sid}/curves", {"ch": 0}),
           (f"/items/{sid}/measure", {"a": 0.1, "b": 0.6, "ch": 0}), (f"/projects/{pid}/augment", {}), ("/versions/1", {}), ("/versions/1/export", {"format": "coco", "files": "true"}), ("/smart/models", {}), ("/ai", {}), ("/ai/runs/1", {}), (f"/projects/{pid}/ai", {}), (f"/items/{iid}/suggestions", {}), ("/health", {})]
    write = [("patch", "/me", {"theme": "orange", "match_system": False, "keys": {"box": "b"}}), ("post", "/me/password", {"old": PW, "new": PW}), ("post", "/auth/active", None), ("post", "/people", {"name": "New", "role": "annotator", "password": PW}),
             ("patch", f"/people/{w['uid']}", {"name": "Lina", "role": "annotator", "active": True, "password": PW}), ("post", "/projects", {"name": "P", "kind": "voice", "voice_type": "speech"}), ("post", "/sample", {"kind": "x", "voice_type": "speech"}),
             ("patch", f"/projects/{pid}", {"pitch": [75, 600], "skeleton": {"points": ["a", "b"], "edges": [[0, 1]]}, "name": "Garden", "review": True, "keep_groups": False}), ("patch", f"/projects/{vpid}", {"pitch": [75, 600], "voice_type": "speech"}),
             ("post", f"/projects/{pid}/delete", {"name": "not this"}), ("post", f"/projects/{pid}/groups", {"name": "G"}), ("patch", f"/groups/{w['gid']}", {"name": "G2", "assignee_id": w["uid"]}), ("post", f"/projects/{pid}/share", {"user_ids": [w["uid"]]}),
             ("put", f"/projects/{pid}/labels", [{"id": w["label"], "name": "Cat", "color": "#3B8EEA"}]), ("post", f"/projects/{pid}/bulk", {"ids": [iid], "group_id": w["gid"], "status": "todo", "assignee_id": w["uid"]}),
             ("post", f"/projects/{pid}/remove-files", {"ids": [999999]}), ("put", f"/items/{iid}/labels", {"rev": 0, "anns": [w["box"]]}), ("put", f"/items/{sid}/labels", {"rev": 0, "anns": [w["part"]]}), ("post", f"/items/{iid}/finish", None), ("post", f"/items/{iid}/verdict", {"ok": True}),
             ("post", f"/items/{iid}/comments", {"text": "Hi", "x": 3, "y": 4, "t": None}), ("patch", f"/comments/{w['cid']}", {"text": "Hi", "resolved": True}), ("post", f"/projects/{pid}/twice", {"user_id": w["uid"], "share": 0.5}), ("post", f"/items/{iid}/use-second", None),
             ("post", f"/projects/{pid}/import-labels", None), ("post", f"/projects/{pid}/split", {"train": 70, "val": 20, "test": 10}), ("post", f"/projects/{pid}/regroup", {"mode": "folder"}),
             ("post", f"/projects/{pid}/augment/preview", {"steps": {"flip": 50}, "copies": 2, "seed": 1, "only": "all", "item": iid, "look": 0}), ("post", f"/projects/{vpid}/augment/preview", {"steps": {"noise": 10}, "copies": 2, "seed": 1, "only": "all", "item": sid, "look": 0}),
             ("post", f"/items/{iid}/smart-select", {"points": [[1, 2, 1]]}), ("post", f"/items/{sid}/smart-split", {"ch": 0, "gap": 0.35, "quiet": 0.5}), ("post", f"/items/{sid}/transcribe", {"a": 0, "b": 1, "ch": 0, "language": "en"}),
             ("post", f"/projects/{pid}/ai/plan", {"mode": "suggest", "limit": 1, "items": [iid], "again": False}), ("post", f"/projects/{pid}/ai/runs", {"mode": "suggest", "limit": 1}), ("patch", f"/projects/{pid}/ai", {"who": "owner", "rules": "x"}), ("post", "/ai/runs/1/stop", None), ("post", "/suggestions/1", {"state": "accepted"}),
             ("post", "/suggestions/1/use", None), ("post", "/suggestions/1/undo", None), ("post", "/smart/models/none", None), ("delete", "/smart/models/none", None), ("delete", "/versions/999999", None), ("delete", "/groups/999999", None), ("delete", "/comments/999999", None), ("delete", "/ai/none", None),
             ("post", "/auth/signin", {"name": "Lina", "password": "wrong"}), ("post", "/auth/recover", {"name": "Lina", "code": "AAAA", "password": PW}), ("post", "/auth/setup", {"name": "Z", "password": PW, "code": ""})]
    return get, write


SHAPES = [("box", {"x": 1, "y": 2, "w": 20, "h": 10}), ("poly", {"pts": [[1, 1], [20, 1], [10, 20]]}), ("line", {"pts": [[1, 1], [20, 1]]}), ("key", {"pts": [[1, 1, 2], [20, 1, 1]]}), ("mask", {"x": 1, "y": 1, "w": 2, "h": 2, "rle": [1, 3]}), ("tag", {}),
          ("seg", {"a": 0.1, "b": 0.5, "ch": 0, "r": {"rough": 1}}), ("flag", {"t": 0.2}), ("freq", {"a": 0.1, "b": 0.5, "lo": 100, "hi": 900})]


def spoil(body, depth=0):
    """The same request with one thing wrong each time."""
    keys = list(body) if isinstance(body, dict) else range(len(body)) if isinstance(body, list) else []
    for k in keys:
        for bad in NASTY:
            b = copy.copy(body)
            b[k] = bad
            yield b, f"{k}={str(bad)[:20]!r}"
        if isinstance(body, dict):
            yield {x: y for x, y in body.items() if x != k}, f"no {k}"
        if isinstance(body[k], (dict, list)) and depth < 4:
            for inner, why in spoil(body[k], depth + 1):
                b = copy.copy(body)
                b[k] = inner
                yield b, f"{k}.{why}"


class Crashes(logging.Handler):
    def __init__(self):
        super().__init__()
        self.seen = {}
        self.now = ""

    def emit(self, r):
        if r.exc_info and r.exc_info[1]:
            e, tb = r.exc_info[1], r.exc_info[2]
            at = ""
            while tb:
                f = tb.tb_frame.f_code.co_filename.replace("\\", "/")
                if "/apm/" in f:
                    at = f"{f.rsplit('/apm/', 1)[1]}:{tb.tb_lineno}"
                tb = tb.tb_next
            self.seen.setdefault((type(e).__name__, at), []).append(f"{self.now}  {str(e)[:120]}")


@pytest.fixture
def crashes():
    h = Crashes()
    logging.getLogger("apm").addHandler(h)
    yield h
    logging.getLogger("apm").removeHandler(h)


def check(r, crashes, unclear):
    if r.headers.get("x-content-type-options") != "nosniff":
        unclear.setdefault(f"{r.status_code} without the safety headers", crashes.now)
    if r.status_code >= 400:
        d = r.json().get("detail") if "json" in r.headers.get("content-type", "") else None
        if not isinstance(d, str) or not d.strip() or BAD_WORDS.search(d) or not d.rstrip().endswith((".", "?", "!")) or len(d) > 400 or re.search(r"the (\d+|body|a|b|d|w|h|ch)\.$", d):
            unclear.setdefault(repr(d)[:160], crashes.now)
    return r


def body_of(b):
    return json.dumps(b, ensure_ascii=True).encode()


HOW = {"content-type": "application/json"}


def report(crashes, unclear, extra=()):
    text = [f"CRASH {k[0]} at {k[1]} ({len(v)}x): {v[0]}" for k, v in crashes.seen.items()] + [f"UNCLEAR {d}  <- {at}" for d, at in unclear.items()] + list(extra)
    assert not text, "\n".join(text)


def all_reads(me, w, crashes, unclear):
    """Every page's data still loads."""
    for path, q in calls(w)[0]:
        crashes.now = f"read again {path}"
        r = check(me.get(path, params=q, ok=None), crashes, unclear)
        assert r.status_code == 200 or "/versions/1" in path or "/runs/1" in path, f"{path}: {r.status_code} {r.text[:200]}"


@pytest.mark.parametrize("k", range(3))
def test_nonsense_in_the_address(k, crashes):
    (me, w), unclear = world(), {}
    get, write = calls(w)
    for path, q in get[k::3]:
        for bad in QUERY:
            for name in q:
                crashes.now = f"get {path} {name}={bad[:20]}"
                check(me.get(path + "?" + "&".join(f"{a}={bad if a == name else b}" for a, b in q.items()), ok=None), crashes, unclear)
    for verb, path, body in [("get", p, None) for p, _ in get[k::3]] + write[k::3]:
        if re.search(r"/\d+", path):
            for bad in IDS:
                there = re.sub(r"/\d+", "/" + bad, path, count=1)
                crashes.now = f"{verb} {there[:60]}"
                r = check(me.c.request(verb, "/api" + there, content=body_of(body) if body is not None else None, headers=HOW), crashes, unclear)
                assert r.status_code >= 400, f"{crashes.now} was accepted: {r.text[:100]}"
    all_reads(me, w, crashes, unclear)
    report(crashes, unclear)


@pytest.mark.parametrize("k", range(6))
def test_nonsense_in_what_is_sent(k, crashes, monkeypatch):
    from apm.routers import auth

    monkeypatch.setattr(auth.throttle, "check", lambda *a, **k: None, raising=False)
    (me, w), unclear = world(), {}
    for verb, path, body in calls(w)[1][k::6]:
        for raw in BODIES if body is not None else BODIES[:1]:
            crashes.now = f"{verb} {path} raw {raw[:12]!r}"
            check(me.c.request(verb, "/api" + path, content=raw, headers=HOW), crashes, unclear)
        for b, why in spoil(body) if body is not None else ():
            if path.endswith("/labels") and isinstance(b, dict) and "rev" in b and not why.startswith("rev"):
                now = me.get(path.replace("/labels", "/work"), ok=None)
                b["rev"] = now.json()["rev"] if now.status_code == 200 else 0
            crashes.now = f"{verb} {path} {why}"
            r = check(me.c.request(verb, "/api" + path, content=body_of(b), headers=HOW), crashes, unclear)
            if r.status_code == 401 and not path.startswith("/auth"):  # a strange new password that was accepted
                unclear.setdefault("signed the person out", crashes.now)
                me.post("/auth/signin", json={"name": "Sara", "password": PW}, ok=None)
        me.c.cookies.clear() if path == "/auth/signin" else None
        if path == "/auth/signin":
            me.post("/auth/signin", json={"name": "Sara", "password": PW})
        all_reads(me, w, crashes, unclear)
    report(crashes, unclear)


@pytest.mark.parametrize("k", range(3))
def test_nonsense_in_every_shape(k, crashes):
    (me, w), unclear = world(), {}
    for kind, data in SHAPES[k::3]:
        voice, kept = kind in ("seg", "flag", "freq"), {}
        iid, label = (w["sid"], w["vlabel"]) if voice else (w["iid"], w["label"])
        for d, why in [(data, "good"), *spoil(data)]:
            crashes.now = f"{kind} {why}"
            r = check(me.c.put(f"/api/items/{iid}/labels", content=body_of({"rev": me.get(f"/items/{iid}/work")["rev"], "anns": [{"uid": "shape001", "kind": kind, "label_id": label, "data": d}]}), headers=HOW), crashes, unclear)
            assert why != "good" or r.status_code == 200, r.text
            if r.status_code == 200:
                now = me.get(f"/items/{iid}/work")["anns"][0]
                kept.setdefault(json.dumps(now["data"]), {"uid": f"shape{len(kept):03}", "kind": kind, "label_id": label, "data": now["data"]})
        # whatever was accepted must also export, augment and measure
        pid = w["vpid"] if voice else w["pid"]
        crashes.now = f"{kind}, all accepted shapes together"
        check(me.c.put(f"/api/items/{iid}/labels", content=body_of({"rev": me.get(f"/items/{iid}/work")["rev"], "anns": list(kept.values())}), headers=HOW), crashes, unclear)
        for f in formats.VOICE_FORMATS if voice else formats.IMAGE_FORMATS:
            crashes.now = f"{kind} exported as {f}: {list(kept)}"
            assert check(me.get(f"/projects/{pid}/export", params={"format": f, "only": "all"}, ok=None), crashes, unclear).status_code == 200, crashes.now
        crashes.now = f"{kind} augmented"
        assert check(me.post(f"/projects/{pid}/augment/preview", json={"steps": {"noise": 10}, "copies": 2, "seed": 1, "only": "all", "item": iid, "look": 0}, ok=None), crashes, unclear).status_code == 200, crashes.now
        all_reads(me, w, crashes, unclear)
    report(crashes, unclear)


# ---------------------------------------------------------------- files
def saved(im, fmt, **kw):
    b = io.BytesIO()
    im.save(b, fmt, **kw)
    return b.getvalue()


def riff(data: bytes, rate=16000, ch=1, bits=16, kind=1, claim=None):
    n = len(data) if claim is None else claim
    return b"RIFF" + struct.pack("<I", (36 + n) & 0xFFFFFFFF) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, kind, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits) + b"data" + struct.pack("<I", n) + data


def bomb(w, h):
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(1000))) + chunk(b"IEND", b"")


def exif(**tags):
    e = Image.Exif()
    for k, v in tags.items():
        e[int(k[1:])] = v
    return e


def pictures() -> dict[str, tuple[bytes, bool | None]]:
    """Name: (content, whether the app should take it). None means either is fine, as long as nothing breaks."""
    rgb = Image.fromarray(np.random.default_rng(1).integers(0, 255, (40, 60, 3), dtype=np.uint8))
    jpg, good = saved(rgb, "JPEG"), saved(rgb, "PNG")
    f = np.linspace(-5, 9, 2400, dtype=np.float32).reshape(40, 60)
    nan = f.copy()
    nan[3:9] = np.nan
    nan[20] = np.inf
    return {
        "empty.png": (b"", False), "one byte.jpg": (b"\xff", False), "noise.png": (random.Random(1).randbytes(5000), False), "text.jpg": (b"hello " * 100, False), "page.png": (b"<html><script>alert(1)</script></html>", False),
        "half.png": (good[: len(good) // 2], False), "half.jpg": (jpg[: len(jpg) // 2], False), "head only.png": (good[:33], False), "sound.png": (wav(), False), "wrong ending.png": (saved(rgb, "JPEG", quality=90), True),
        "moving.webp": (saved(rgb, "WEBP", save_all=True, append_images=[rgb.rotate(90)]), True), "print.jpg": (saved(rgb.convert("CMYK"), "JPEG"), True), "deep.png": (saved(Image.fromarray((np.abs(f) * 7000).astype(np.uint16)), "PNG"), True),
        "one bit.png": (saved(rgb.convert("1"), "PNG"), True), "few colours.png": (saved(rgb.convert("P"), "PNG", transparency=0), True), "grey alpha.png": (saved(rgb.convert("LA"), "PNG"), True), "clear.png": (saved(rgb.convert("RGBA"), "PNG"), True),
        "science.tif": (saved(Image.fromarray(f), "TIFF"), True), "holes.tif": (saved(Image.fromarray(nan), "TIFF"), True), "only nan.tif": (saved(Image.fromarray(np.full((9, 9), np.nan, np.float32)), "TIFF"), True), "pages.tiff": (saved(rgb, "TIFF", save_all=True, append_images=[rgb]), True),
        "lab.tif": (saved(rgb.convert("LAB"), "TIFF"), True), "old.bmp": (saved(rgb, "BMP"), True), "dot.png": (png(1, 1), True), "tall.png": (saved(Image.new("L", (1, 20_000), 90), "PNG"), True), "wide.png": (saved(Image.new("L", (20_000, 1), 90), "PNG"), True),
        "bomb.png": (bomb(60_000, 60_000), False), "zero.png": (bomb(0, 0), False), "lies.png": (bomb(500, 500), None), "print page.png": (b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n", False), "paper.jpg": (b"%PDF-1.4\n%\xe2\xe3\n", False),
        "phone.jpg": (b"\0\0\0\x18ftypheic\0\0\0\0mif1heic" + bytes(200), False), "sideways.jpg": (saved(rgb, "JPEG", exif=exif(_274=6)), True), "strange turn.jpg": (saved(rgb, "JPEG", exif=exif(_274=77)), True), "no date.jpg": (saved(rgb, "JPEG", exif=exif(_306="0000:00:00 00:00:00")), True),
        "word date.jpg": (saved(rgb, "JPEG", exif=exif(_306="yesterday")), True), "broken notes.jpg": (saved(rgb, "JPEG", exif=b"Exif\0\0II*\0\xff\xff\xff\xff" + bytes(20)), True), "tail.png": (saved(rgb.rotate(3), "PNG") + b"junk" * 50, True),
        "vector.svg": (b"<svg xmlns='http://www.w3.org/2000/svg'/>", False), "photo.heic": (b"x", False), "nothing": (good, False), ".png": (good, False),
    }


def recordings() -> dict[str, tuple[bytes, bool | None]]:
    t = np.arange(16000) / 16000
    x = 0.4 * np.sin(2 * np.pi * 220 * t)
    f, s16 = x.astype("<f4"), (x * 32767).astype("<i2").tobytes()
    odd = f.copy()
    odd[100:200], odd[300], odd[400] = np.nan, np.inf, -np.inf
    return {
        "empty.wav": (b"", False), "head only.wav": (riff(b""), False), "noise.mp3": (random.Random(2).randbytes(9000), None), "text.wav": (b"hello " * 100, False), "picture.wav": (png(), False), "picture.mp3": (png(), False), "page.ogg": (b"<html>", False), "text.flac": (b"fLaC" + b"x" * 500, False),
        "half.wav": (riff(s16[:9001], claim=len(s16)), True), "too long a claim.wav": (riff(s16, claim=0xFFFFFFF0), True), "no length.wav": (riff(s16, claim=0), None), "nan.wav": (riff(odd.tobytes(), kind=3, bits=32), True), "all nan.wav": (riff(np.full(9000, np.nan, "<f4").tobytes(), kind=3, bits=32), True),
        "loud.wav": (riff((f * 1e30).astype("<f4").tobytes(), kind=3, bits=32), True), "eight bit.wav": (riff(((x + 1) * 127).astype(np.uint8).tobytes(), bits=8), True), "silent.wav": (riff(bytes(32000)), True), "one sample.wav": (riff(b"\1\0"), False), "short.wav": (riff(s16[:640]), None),
        "eight sides.wav": (riff(np.repeat((x * 32767).astype("<i2"), 8).tobytes(), ch=8), True), "fast.wav": (riff(s16 * 6, rate=192_000), True), "slow.wav": (riff(s16[:8000], rate=1000), None), "one a second.wav": (riff(s16[:200], rate=1), False), "no speed.wav": (riff(s16, rate=0), False),
        "no sides.wav": (riff(s16, ch=0), False), "steady.wav": (riff(np.full(9000, 20000, "<i2").tobytes()), True), "film.mp4": (b"x", False), "voice.aac": (b"x", False),
    }


def look_at_all(me, pid, kind, crashes, unclear):
    """Opens every file of a project the way the pages do, and then makes copies and exports."""
    for i in me.get(f"/projects/{pid}/items", params={"limit": 500})["items"]:
        n, iid = i["name"], i["id"]
        paths = [f"/items/{iid}/file", f"/items/{iid}/work"]
        if kind == "image":
            paths += [f"/items/{iid}/thumb"]
            box = {"kind": "box", "data": {"x": 0, "y": 0, "w": 1, "h": 1}}
        else:
            e = i["duration"]
            paths += [f"/items/{iid}/sound", f"/items/{iid}/wave", f"/items/{iid}/samples?a=0&b={min(e, 0.5)}", f"/items/{iid}/spectrogram?a=0&d={e}&w=64&h=64", f"/items/{iid}/curves", f"/items/{iid}/measure?a=0&b={e}"]
            box = {"kind": "seg", "data": {"a": 0, "b": e}}
        for p in paths:
            crashes.now = f"{n}: {p}"
            r = check(me.get(p, ok=None), crashes, unclear)
            assert r.status_code == 200, f"{n}: {p}: {r.status_code} {r.text[:200]}"
        crashes.now = f"{n}: saving a label"
        r = check(me.put(f"/items/{iid}/labels", json={"rev": 0, "anns": [box | {"uid": "file0001", "label_id": None}]}, ok=None), crashes, unclear)
        assert r.status_code == 200, f"{n}: {r.text}"
        if kind == "voice":
            check(me.post(f"/items/{iid}/smart-split", json={}, ok=None), crashes, unclear)
        known = me.get(f"/projects/{pid}/augment")["steps"]
        for some in [list(known)[k::3] for k in range(3)]:  # every kind of change, at its strongest
            steps = {k: known[k]["most"] for k in some}
            crashes.now = f"{n}: changed with {steps}"
            r = check(me.post(f"/projects/{pid}/augment/preview", json={"steps": steps, "item": iid}, ok=None), crashes, unclear)
            assert r.status_code == 200, f"{crashes.now}: {r.text}"
    some = me.get(f"/projects/{pid}/order")
    for f in formats.IMAGE_FORMATS if kind == "image" else formats.VOICE_FORMATS:
        crashes.now = f"export as {f}"
        r = check(me.get(f"/projects/{pid}/export", params={"format": f, "only": "all", "files": True}, ok=None), crashes, unclear)
        assert r.status_code == (200 if some else 409), f"{f}: {r.text}"


@pytest.mark.parametrize("kind", ["image", "voice"])
def test_odd_files(kind, crashes):
    (me, _), unclear, wrong = world(), {}, []
    files = pictures() if kind == "image" else recordings()
    pid = me.post("/projects", json={"name": "Odd", "kind": kind, "voice_type": "health" if kind == "voice" else None})["id"]
    for n, (raw, want) in files.items():
        crashes.now = f"adding {n}"
        r = check(send(me, pid, {n: raw}, ok=None), crashes, unclear)
        if r.status_code != 200:
            wrong.append(f"{n}: {r.status_code} {r.text}")
            continue
        d = r.json()
        why = d["skipped"][0]["why"] if d["skipped"] else None
        if want is not None and (why is None) != want:
            wrong.append(f"{n}: {'taken' if want is False else 'refused: ' + str(why)}")
        if why and (BAD_WORDS.search(why) or not why.endswith(".")):
            wrong.append(f"{n}: unclear message {why!r}")
    me.post(f"/projects/{pid}/regroup", json={"mode": "date"})
    me.patch(f"/projects/{pid}", json={"draft": False})
    look_at_all(me, pid, kind, crashes, unclear)
    report(crashes, unclear, wrong)


def packed(files: dict, **kw) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", **kw) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return b.getvalue()


def test_odd_zips(crashes):
    (me, _), unclear = world(), {}
    good = packed({"a/one.png": png(), "a/two.png": png()})
    locked = bytearray(packed({"one.png": png()}))
    for sig, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        locked[locked.index(sig) + at] |= 1
    odd = bytearray(packed({"one.png": png(), "two.png": png()}))
    for sig, at in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):
        odd[odd.index(sig) + at] = 77  # an unknown way of packing
    dates = bytearray(packed({"one.png": png()}))
    for sig, at in ((b"PK\x03\x04", 10), (b"PK\x01\x02", 12)):
        i = dates.index(sig) + at
        dates[i : i + 4] = b"\xff\xff\xff\xff"
    hurt = bytearray(packed({"one.png": png(), "two.png": png()}, compression=zipfile.ZIP_DEFLATED))
    hurt[60:90] = bytes(30)
    cases = {"empty.zip": (b"", 0, "damaged"), "text.zip": (b"hello", 0, "damaged"), "half.zip": (good[: len(good) // 2], 0, "damaged"), "nothing in it.zip": (packed({}), 0, None), "locked.zip": (bytes(locked), 0, "password"), "odd.zip": (bytes(odd), 1, "damaged"),
             "dates.zip": (bytes(dates), 1, None), "hurt.zip": (bytes(hurt), 1, "damaged"), "slip.zip": (packed({"../../../evil.png": png(), "/abs/evil2.png": png(), "C:\\x\\evil3.png": png()}), 3, None), "inner.zip": (packed({"more.zip": good}), 0, "type of file"),
             "names.zip": (packed({"\u202egnp.exe.png": png(), "a" * 300 + ".png": png(), "CON.png": png(), "ملف 1.png": png(), "a\nb.png": png()}), 5, None), "twins.zip": (packed({"a/x.png": png(), "b/x.png": png()}), 2, None)}
    for n, (raw, added, why) in cases.items():
        pid = me.post("/projects", json={"name": n, "kind": "image"})["id"]
        crashes.now = n
        r = check(send(me, pid, {n: raw}, ok=None), crashes, unclear)
        assert r.status_code == 200, f"{n}: {r.text}"
        d = r.json()
        assert d["added"] == added, f"{n}: {d}"
        assert (why in d["skipped"][0]["why"]) if why else not d["skipped"], f"{n}: {d}"
        look_at_all(me, pid, "image", crashes, unclear)
    report(crashes, unclear)


# ---------------------------------------------------------------- label files
TEXTS = ["", " ", "\n\n\n", "\ufeff", "null", "[]", "{}", "0", "NaN", "{" * 3000, "[" * 200_000, '"' * 30_000, "<" * 30_000, "\t" * 5000, "a,b,c\n1,2,3", "<?xml version='1.0'?><annotation/>", "WEBVTT", "File type = \"ooTextFile\"", "0 " * 5000, "SPEAKER", "-1 -1 -1 -1 -1", "0 nan nan nan nan", "0 inf 0 0 0", "1e400 0 0 1 1",
         '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;"><!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;"><!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;"><!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;"><!ENTITY g "&f;&f;&f;&f;&f;&f;&f;&f;&f;&f;">]><annotation><filename>&g;</filename></annotation>',
         '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///C:/Windows/win.ini">]><annotation><filename>&a;</filename><object><name>&a;</name></object></annotation>']


def hurt(raw: bytes, rnd: random.Random) -> bytes:
    """A file somebody edited badly."""
    t = raw
    for _ in range(rnd.choice([1, 1, 2, 4])):
        i, j = sorted(rnd.randrange(len(t) + 1) for _ in range(2)) if t else (0, 0)
        numbers = [m.span() for m in re.finditer(rb"-?\d+(\.\d+)?", t)]
        do = rnd.randrange(7)
        if do == 0:
            t = t[:i]
        elif do == 1:
            t = t[:i] + t[min(j, i + 40) :]
        elif do == 2:
            t = t[:i] + rnd.randbytes(3) + t[i:]
        elif do == 3 and numbers:
            for a, b in sorted(rnd.sample(numbers, min(3, len(numbers))), reverse=True):
                t = t[:a] + rnd.choice([b"NaN", b"-5", b"1e999", b"99999999999999999999999", b"", b'"x"', b"null", b"0", b"[]", b"-Infinity"]) + t[b:]
        elif do == 4:
            t = t.replace(*rnd.choice([(b'"', b""), (b"\n", b" "), (b":", b""), (b"[", b"{"), (b"<", b""), (b"\t", b" "), (b",", b";"), (b".", b","), (b"name", b"nam"), (b"image_id", b"x"), (b"files", b"filez")]))
        elif do == 5:
            t = t[i:j] + t
        else:
            words = [m.span() for m in re.finditer(rb'"[^"\n]*"', t)]
            if words:
                a, b = rnd.choice(words)
                t = t[:a] + rnd.choice([b"null", b"5", b"[]", b"{}", b"true", b'"\\ud800"', b'"\\u0000"', b'"' + b"x" * 30_000 + b'"']) + t[b:]
    return t


@pytest.mark.parametrize("kind", ["image", "voice"])
@pytest.mark.parametrize("k", range(4))
def test_damaged_label_files(kind, k, crashes):
    (me, w), unclear, rnd = world(), {}, random.Random(k)
    pid, iid, label = (w["pid"], w["iid"], w["label"]) if kind == "image" else (w["vpid"], w["sid"], w["vlabel"])
    shapes_ = [{"uid": f"shape{n:03}", "kind": a, "label_id": label, "data": d, "text": "hello there"} for n, (a, d) in enumerate(SHAPES) if (a in ("seg", "flag", "freq")) == (kind == "voice")]
    me.put(f"/items/{iid}/labels", json={"rev": me.get(f"/items/{iid}/work")["rev"], "anns": shapes_})
    good = {}
    for f in formats.VOICE_FORMATS if kind == "voice" else formats.IMAGE_FORMATS:
        z = zipfile.ZipFile(io.BytesIO(me.get(f"/projects/{pid}/export", params={"format": f, "only": "all"}).content))
        good |= {f"{f}/{n}": z.read(n) for n in z.namelist() if not n.endswith((".png", "about.txt")) and z.read(n).strip()}
    names = sorted({n.rsplit("/", 1)[-1] for n in good} | {me.get(f"/items/{iid}")["name"].rsplit(".", 1)[0] + e for e in (".txt", ".json", ".xml", ".csv", ".yaml", ".TextGrid", ".rttm", ".srt", ".vtt", ".names")})
    tries = [(n, t.encode("utf-8", "surrogatepass")) for n in names for t in TEXTS][k::4] + [(n, r.encode(e, "ignore")) for n in names[k::4] for r in ("0 0.5 0.5 0.1 0.1\n",) for e in ("utf-16", "utf-16-be", "utf-32")]
    tries += [(n.rsplit("/", 1)[-1], hurt(raw, rnd)) for n, raw in good.items() for _ in range(12)]
    slow = []
    for n, raw in tries:
        crashes.now = f"{n}: {raw[:300]!r}"
        send(me, pid, {n: raw})
        t0 = time.monotonic()
        r = check(me.post(f"/projects/{pid}/import-labels", ok=None), crashes, unclear)
        if time.monotonic() - t0 > 3:
            slow.append(f"SLOW {time.monotonic() - t0:.1f}s {n}: {raw[:80]!r}")
        for p in r.json().get("problems", []):
            if BAD_WORDS.search(p.replace(n, "")) or not p.endswith("."):
                unclear.setdefault(p[:200], crashes.now[:200])
    assert me.post(f"/projects/{pid}/import-labels")["files"] == 0  # nothing strange is left waiting
    all_reads(me, w, crashes, unclear)
    now = me.get(f"/items/{iid}/work")  # and what came in can be saved again from the page
    r = me.put(f"/items/{iid}/labels", json={"rev": now["rev"], "anns": [{x: a[x] for x in ("uid", "kind", "label_id", "data", "text")} for a in now["anns"]]}, ok=None)
    assert r.status_code == 200, r.text
    report(crashes, unclear, slow)


def test_a_bad_line_does_not_lose_the_rest():
    me, w = world()
    pid, name = w["pid"], me.get(f"/items/{w['iid']}")["name"]
    stem = name.rsplit(".", 1)[0]

    def bring(files):
        send(me, pid, files)
        return me.post(f"/projects/{pid}/import-labels")

    r = bring({"classes.txt": b"Cat\nDog\n", f"{stem}.txt": b"0 0.5 0.5 0.2 0.2\n1 oops 0.5 0.2 0.2\n1 0.3 0.3 0.1 0.1\n0 120 80 40 40\n"})
    assert r["added"] == 2 and r["problems"] == [f"{stem}.txt: 2 lines could not be read and were left out. The first is line 2."]
    r = bring({"x.json": json.dumps({"images": [{"id": 1, "file_name": name}], "categories": [{"id": 1, "name": "Cat"}], "annotations": [{"image_id": 9, "category_id": 1, "bbox": [1, 1, 5, 5]}, {"image_id": 1, "category_id": 1, "bbox": [1, 1, 5, 5]}]}).encode()})
    assert r["added"] == 1 and r["problems"] == ["x.json: label 1 could not be read and was left out."]
    assert bring({"x.json": b'{"a": 1,\n "b": }'})["problems"] == ["x.json: this is not a complete JSON file. The problem is at line 2."]
    assert bring({"y.xml": b"<annotation>\n<object></annotation>"})["problems"] == ["y.xml: this is not a complete XML file. The problem is at line 2."]


# ---- starting the app when something is wrong with the computer
def start(data, port, *args, wait=40, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("APM_")} | {"APM_DATA": str(data), "APM_PORT": str(port), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"} | env
    p = subprocess.Popen([sys.executable, "-m", "apm", *args], cwd=SERVER, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    if not wait:
        return p
    try:
        return p.communicate(timeout=wait)[0], p.returncode
    finally:
        p.kill()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def answers(port, seconds=40):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/auth/state", timeout=2).read())
        except OSError:
            time.sleep(0.2)
    raise AssertionError("the app did not start")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows counts reserved memory, Linux does not")
def test_an_idle_app_is_small(tmp_path):
    ask = "import apm.main, ctypes as c\nk = c.WinDLL('kernel32'); k.GetCurrentProcess.restype = c.c_void_p\nb = (c.c_size_t * 10)(80)\nc.WinDLL('psapi').GetProcessMemoryInfo(c.c_void_p(k.GetCurrentProcess()), b, 80)\nprint(b[9] >> 20)"
    e = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS" and not k.startswith("APM_")} | {"APM_DATA": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, "-c", ask], cwd=SERVER, env=e, capture_output=True, text=True, timeout=60)
    assert 50 < int(r.stdout) < 600, r.stderr  # it was 1,700 MB on a computer with 28 threads


def test_it_stops_when_the_portable_window_closes(tmp_path):
    port, e = free_port(), {k: v for k, v in os.environ.items() if not k.startswith("APM_")}
    e |= {"APM_DATA": str(tmp_path / "data"), "APM_PORT": str(port), "APM_STOP_WITH_PARENT": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.Popen([sys.executable, "-m", "apm"], cwd=SERVER, env=e, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        assert answers(port)["setup"] is True  # it must also start while its input is held open
        time.sleep(1)
        assert p.poll() is None
        p.stdin.close()
        assert p.wait(15) == 0
        assert not (tmp_path / "data/annotation.db-wal").exists()
    finally:
        p.kill()
        p.stdout.close()


@pytest.mark.parametrize("what", ["damaged database", "empty database", "word as port", "large port", "file as folder", "port in use"])
def test_a_bad_start_is_explained(what, tmp_path):
    port, data, says = free_port(), tmp_path / "data", ""
    if what in ("damaged database", "empty database"):
        data.mkdir()
        (data / "annotation.db").write_bytes(b"this is not a database at all. " * 300 if what.startswith("damaged") else b"")
        says = "The database is damaged"
    elif what == "word as port":
        port, says = "four", "is not a number"
    elif what == "large port":
        port, says = 99999, "Choose a number from 1024 to 65535"
    elif what == "file as folder":
        data.write_text("hello")
        says = "cannot use its data folder"
    if what == "empty database":  # the same as a new one
        p = start(data, port, wait=0)
        try:
            assert answers(port)["setup"] is True
        finally:
            p.kill()
            p.communicate()
        return
    with socket.socket() as other:
        if what == "port in use":
            other.bind(("127.0.0.1", port))
            other.listen()
            says = f"another program is using port {port}"
        out, code = start(data, port)
    assert code == 1 and says in out and "Traceback" not in out, out


def test_starting_twice_at_the_same_moment(tmp_path):
    port = free_port()
    two = [start(tmp_path / "data", port, wait=0) for _ in range(2)]
    try:
        answers(port)
        end = time.monotonic() + 20
        while time.monotonic() < end and all(p.poll() is None for p in two):
            time.sleep(0.2)
        gone = [p for p in two if p.poll() is not None]
        assert len(gone) == 1 and gone[0].returncode == 0
        out = gone[0].communicate()[0]
        assert "already running" in out and "Traceback" not in out, out
        answers(port, 5)
    finally:
        for p in two:
            p.kill()


def test_putting_a_backup_back_after_the_database_was_damaged(tmp_path):
    data, port, copies = tmp_path / "data", free_port(), tmp_path / "copies"
    env = {k: v for k, v in os.environ.items() if not k.startswith("APM_")} | {"APM_DATA": str(data), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    tool = lambda *a: subprocess.run([sys.executable, "-m", "apm.backup", *map(str, a)], cwd=SERVER, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)  # noqa: E731

    def visit(method, path, body=None, cookie=""):
        q = urllib.request.Request(f"http://127.0.0.1:{port}/api{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers={"x-apm": "1", "content-type": "application/json", "cookie": cookie})
        with urllib.request.urlopen(q, timeout=20) as r:
            return json.loads(r.read()), (r.headers.get("set-cookie") or "").split(";")[0]

    p = start(data, port, wait=0)
    try:
        answers(port)
        _, me = visit("POST", "/auth/setup", {"name": "Sara", "password": PW})
        pid = visit("POST", "/sample", {"kind": "image"}, me)[0]["id"]
    finally:
        p.kill()
        p.communicate()
    made = tool("save", copies)
    assert made.returncode == 0, made.stderr
    for f in data.glob("annotation.db*"):
        f.write_bytes(b"\x13" * 5000)
    out, code = start(data, port)
    assert code == 1 and "The database is damaged" in out and "read me file" in out, out
    again = tool("restore", next(copies.glob("*.zip")))
    assert again.returncode == 1 and "Traceback" not in again.stderr and "damaged" in again.stderr, again.stderr
    for f in list(data.glob("annotation.db*")):
        f.rename(f.with_name("damaged-" + f.name))
    back = tool("restore", next(copies.glob("*.zip")))
    assert back.returncode == 0 and "Restored 1 people, 1 projects" in back.stdout, back.stderr
    p = start(data, port, wait=0)
    try:
        answers(port)
        _, me = visit("POST", "/auth/signin", {"name": "Sara", "password": PW})
        assert len(visit("GET", f"/projects/{pid}/order", cookie=me)[0]) == 4
    finally:
        p.kill()
        p.communicate()
    for words in (("check", tmp_path / "no such file.zip"), ("save", data / "projects" / "in here")):
        bad = tool(*words)
        assert bad.returncode == 1 and "Traceback" not in bad.stderr and len(bad.stderr.strip()) > 20, bad.stderr


def test_a_damaged_key_file_only_loses_the_saved_ai_keys(monkeypatch, tmp_path):
    from apm import config, security

    monkeypatch.setattr(config, "SECRET_FILE", tmp_path / "secret.key")
    kept = security.encrypt("my key")
    assert security.decrypt(kept) == "my key"
    (tmp_path / "secret.key").write_bytes(b"\x00\xffnot a key")
    assert security.decrypt(kept) == "" and security.decrypt(security.encrypt("new key")) == "new key"
    assert [f.name.startswith("secret.key.damaged") for f in tmp_path.iterdir()].count(True) == 1


def test_an_export_is_made_first_and_then_fetched():
    me, w = world()
    r = me.get(f"/projects/{w['pid']}/export", params={"format": "json", "only": "all", "ready": True})
    got = me.get(r["url"], params={"name": 'odd / name? "x"\r\n.zip' + "y" * 400})
    assert zipfile.ZipFile(io.BytesIO(got.content)).testzip() is None and "\n" not in got.headers["content-disposition"]
    for key in (r["url"].rsplit("/", 1)[1], "a" * 32, "..%2F..%2Fsecret", "x"):  # it can be fetched once, and nothing else can be reached this way
        assert me.get(f"/exports/{key}", ok=404)
    with_none = me.post("/projects", json={"name": "Empty", "kind": "image"})
    assert "no files yet" in me.get(f"/projects/{with_none['id']}/export", params={"format": "json", "only": "all", "ready": True}, ok=409).json()["detail"]
