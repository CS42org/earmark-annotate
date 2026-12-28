"""Phase 3: speech and whole clips."""
import io
import json

import numpy as np
import pytest
import soundfile as sf
from PIL import Image

from test_phase2 import ann, items, make, put


def tone(hz=1000.0, seconds=2.0, rate=16000, fmt="WAV", start=0.5, stop=1.5, ch=1, right=None):
    """Silence, a tone from "start" to "stop", silence again."""
    t = np.arange(int(seconds * rate)) / rate
    x = np.where((t >= start) & (t < stop), 0.5 * np.sin(2 * np.pi * hz * t), 0)
    if ch == 2:
        x = np.stack([x, 0.5 * np.sin(2 * np.pi * right * t)], 1)
    b = io.BytesIO()
    sf.write(b, x, rate, format=fmt)
    return b.getvalue()


def clip(owner, raw, name="a.wav", **kw):
    p = make(owner, kind="voice", files={name: raw}, voice_type=kw.pop("voice_type", "speech"))
    return p, items(owner, p["id"])[0]


@pytest.mark.parametrize("fmt,name", [("WAV", "a.wav"), ("FLAC", "a.flac"), ("MP3", "a.mp3"), ("OGG", "a.ogg")])
def test_the_playing_copy_keeps_exact_times(owner, fmt, name):
    """Wave, sound and labels must agree to within a hundredth of a second, whatever the file type."""
    p, i = clip(owner, tone(fmt=fmt), name)
    r = owner.get(f"/items/{i['id']}/sound")
    x, rate = sf.read(io.BytesIO(r.content))
    assert rate == 16000 and x.ndim == 1 and abs(len(x) / rate - i["duration"]) < 0.002 and abs(i["duration"] - 2) < 0.08
    loud = np.flatnonzero(np.abs(x) > 0.2) / rate
    assert abs(loud[0] - 0.5) < 0.012 + (0.06 if fmt == "MP3" else 0) and abs(loud[-1] - loud[0] - 1) < 0.012
    w = owner.get(f"/items/{i['id']}/wave")
    per = float(w.headers["x-per-second"])
    d = np.frombuffer(w.content, np.int8).reshape(-1, 2)
    on = np.flatnonzero(d[:, 1] > 60) / per
    assert abs(on[0] - loud[0]) < 0.011 and abs(on[-1] - loud[-1]) < 0.011
    assert d[:, 1].max() == 127 and abs(float(w.headers["x-top"]) - 0.5) < 0.05


def test_part_requests_work_for_seeking(owner):
    _, i = clip(owner, tone())
    r = owner.c.get(f"/api/items/{i['id']}/sound", headers={"range": "bytes=44-99"})
    assert r.status_code == 206 and len(r.content) == 56


def test_samples_when_zoomed_in(owner):
    _, i = clip(owner, tone())
    r = owner.get(f"/items/{i['id']}/samples", params={"a": 0.6, "b": 0.61})
    x = np.frombuffer(r.content, "<i2") / 32767
    t = 0.6 + np.arange(160) / 16000
    assert len(x) == 160 and np.abs(x - 0.5 * np.sin(2 * np.pi * 1000 * t)).max() < 0.001
    owner.get(f"/items/{i['id']}/samples", params={"a": 1, "b": 1}, ok=422)


@pytest.mark.parametrize("hz,top", [(1000, 8000), (3000, 4000), (440, 8000)])
def test_spectrogram_shows_the_right_pitch_at_the_right_time(owner, hz, top):
    _, i = clip(owner, tone(hz))
    r = owner.get(f"/items/{i['id']}/spectrogram", params={"a": 0, "d": 2, "top": top})
    im = np.asarray(Image.open(io.BytesIO(r.content)))
    assert im.shape == (256, 512)
    row = im[:, 200:300].mean(1).argmax()
    assert abs((255.5 - row) * top / 256 - hz) < 50
    line = im[row] > 150
    assert abs(np.flatnonzero(line)[0] / 256 - 0.5) < 0.04 and abs(np.flatnonzero(line)[-1] / 256 - 1.5) < 0.04
    assert im[:, 20:100].max() < 40
    owner.get(f"/items/{i['id']}/spectrogram", params={"a": 9, "d": 2}, ok=422)


def test_left_and_right_are_kept_apart(owner):
    _, i = clip(owner, tone(800, ch=2, right=2500))
    peak = []
    for ch in (0, 1):
        im = np.asarray(Image.open(io.BytesIO(owner.get(f"/items/{i['id']}/spectrogram", params={"a": 0, "d": 2, "ch": ch}).content)))
        peak.append((255.5 - im[:, 200:300].mean(1).argmax()) * 8000 / 256)
    assert abs(peak[0] - 800) < 50 and abs(peak[1] - 2500) < 50
    left = np.frombuffer(owner.get(f"/items/{i['id']}/wave", params={"ch": 0}).content, np.int8).reshape(-1, 2)
    assert left[:80].max() == 0 and left[120:280, 1].min() > 100


def test_a_long_recording_stays_quick(owner):
    import time

    from apm import sound

    rng = np.random.default_rng(1)
    b = io.BytesIO()
    sf.write(b, rng.normal(0, 0.1, 16000 * 1200).astype(np.float32), 16000, format="FLAC")
    _, i = clip(owner, b.getvalue(), "long.flac")
    owner.get(f"/items/{i['id']}/sound")
    t = time.perf_counter()
    w = owner.get(f"/items/{i['id']}/wave")
    owner.get(f"/items/{i['id']}/spectrogram", params={"a": 0, "d": 1200})
    assert len(w.content) <= 1_500_000 * 2 and time.perf_counter() - t < 4
    old, sound.COPY_BYTES = sound.COPY_BYTES, 20_000_000
    try:
        _, j = clip(owner, b.getvalue(), "long2.flac")
        assert sf.info(io.BytesIO(owner.get(f"/items/{j['id']}/sound").content)).samplerate == 8000
    finally:
        sound.COPY_BYTES = old


def test_images_have_no_sound(owner):
    p = make(owner)
    owner.get(f"/items/{items(owner, p['id'])[0]['id']}/wave", ok=422)


def test_people_only_hear_their_own_files(owner, team):
    _, i = clip(owner, tone())
    for u in ("sound", "wave", "samples?a=0&b=1", "spectrogram?a=0&d=1"):
        team["Lina"].get(f"/items/{i['id']}/{u}", ok=404)


def test_a_whole_clip_gets_one_label(owner):
    p, i = clip(owner, tone(), voice_type="clip")
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "Happy", "color": "#3B8EEA"}, {"name": "Sad", "color": "#F5A524"}])
    ids = [x["id"] for x in owner.get(f"/projects/{p['id']}")["labels"]]
    put(owner, i["id"], 0, ann("a", ids[1], "tag", {}))
    owner.post(f"/items/{i['id']}/finish")
    import csv
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(owner.get(f"/projects/{p['id']}/export", params={"format": "csv", "only": "all"}).content))
    rows = list(csv.DictReader(io.StringIO(z.read("labels.csv").decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["label"] == "Sad" and rows[0]["file"] == "a.wav"
    raw = zipfile.ZipFile(io.BytesIO(owner.get(f"/projects/{p['id']}/export", params={"format": "json", "only": "all"}).content)).read("labels.json")
    assert '"Sad"' in json.dumps(json.loads(raw)["files"])
