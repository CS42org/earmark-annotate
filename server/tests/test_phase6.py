"""Smart select, Smart split, transcription, and getting the models."""
import hashlib
import io
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from conftest import make, png, wav
from PIL import Image, ImageDraw, ImageFilter

from apm import config, shapes, smart

REAL = Path(os.environ.get("APM_REAL_MODELS") or "no models")


@pytest.fixture
def real(monkeypatch):
    """The real models, only read, never changed."""
    monkeypatch.setattr(config, "MODELS_DIR", REAL)
    monkeypatch.setattr(smart, "drop", lambda *a: pytest.fail("a test tried to delete a real model"))
    yield
    smart.rest(everything=True)


sam = pytest.mark.skipif(not (REAL / "sam2.1-small/vision_encoder.onnx_data").is_file(), reason="the Smart select model is not here")
ear = pytest.mark.skipif(not (REAL / "whisper-small/model.bin").is_file() or sys.platform != "win32", reason="needs the small speech model and a Windows voice")


def first(api, p):
    return api.get(f"/projects/{p['id']}/items")["items"][0]["id"]


def scene(draw, size=(900, 600)):
    """A soft, noisy background with one object on it, and exactly where the object is."""
    rng = np.random.default_rng(3)
    y, x = np.mgrid[0 : size[1], 0 : size[0]]
    back = np.stack([120 + x / 12, 150 + y / 10, 140 + x / 20], -1) + rng.normal(0, 5, (size[1], size[0], 3))
    im, m = Image.fromarray(back.clip(0, 255).astype(np.uint8)), Image.new("L", size)
    draw(ImageDraw.Draw(im), (190, 60, 40)), draw(ImageDraw.Draw(m), 255)
    b = io.BytesIO()
    im.filter(ImageFilter.GaussianBlur(0.8)).save(b, "PNG")
    return b.getvalue(), np.asarray(m) > 0


def pick(r):
    return r["sizes"][r["at"]]


def same(data, truth):
    got = shapes.full_mask("mask", data, truth.shape[1], truth.shape[0])
    return (got & truth).sum() / (got | truth).sum()


@sam
@pytest.mark.parametrize("name,draw,at", [
    ("circle", lambda d, c: d.ellipse((300, 180, 520, 400), fill=c), (410, 290)),
    ("star", lambda d, c: d.polygon([(600 + (150 if i % 2 == 0 else 62) * np.sin(i * np.pi / 5), 300 - (150 if i % 2 == 0 else 62) * np.cos(i * np.pi / 5)) for i in range(10)], fill=c), (600, 300)),
    ("small", lambda d, c: d.rounded_rectangle((100, 460, 150, 520), 10, fill=c), (125, 490)),
])
def test_one_click_finds_the_edge(owner, real, name, draw, at):
    im, truth = scene(draw)
    p = make(owner, files={"a.png": im})
    d = pick(owner.post(f"/items/{first(owner, p)}/smart-select", json={"points": [[*at, 1]]}))
    assert same(d, truth) > 0.93, name


@sam
def test_more_clicks_add_and_take_away(owner, real):
    def two(d, c):
        d.ellipse((150, 200, 350, 400), fill=c)
        d.ellipse((500, 200, 700, 400), fill=c)

    im, truth = scene(two)
    iid = first(owner, make(owner, files={"a.png": im}))
    ask = lambda *pts: pick(owner.post(f"/items/{iid}/smart-select", json={"points": pts}))  # noqa: E731
    left = truth.copy()
    left[:, 425:] = False
    assert same(ask([250, 300, 1]), left) > 0.93
    assert same(ask([250, 300, 1], [600, 300, 1]), truth) > 0.9
    assert same(ask([250, 300, 1], [600, 300, 0]), left) > 0.9


@sam
def test_the_second_click_is_quick_and_a_saved_shape_is_accepted(owner, real):
    im, _ = scene(lambda d, c: d.ellipse((300, 180, 520, 400), fill=c))
    p = make(owner, files={"a.png": im})
    iid = first(owner, p)
    owner.post(f"/items/{iid}/smart-look")
    t = time.perf_counter()
    d = pick(owner.post(f"/items/{iid}/smart-select", json={"points": [[410, 290, 1]]}))
    assert time.perf_counter() - t < 0.5
    owner.put(f"/items/{iid}/labels", json={"rev": 0, "anns": [{"uid": "a" * 16, "kind": "mask", "label_id": None, "data": d, "text": None, "source": "smart"}]})
    assert owner.get(f"/items/{iid}/work")["anns"][0]["source"] == "smart"


@sam
def test_the_whole_animal_can_be_reached(owner, real):
    """In the sample drawing. The boxes were read off the picture by eye, not taken from the model."""
    iid = first(owner, make(owner, files={"a.jpg": (Path(smart.__file__).parent / "sample/garden_01.jpg").read_bytes()}))
    ask = lambda *pts: owner.post(f"/items/{iid}/smart-select", json={"points": [[*p, 1] for p in pts]})  # noqa: E731
    near = lambda r, x, y, w, h: max(shapes.iou(("box", {k: d[k] for k in "xywh"}), ("box", {"x": x, "y": y, "w": w, "h": h}), 1200, 750) for d in r["sizes"])  # noqa: E731
    orange, white, owl = (737, 280, 210, 220), (247, 455, 180, 200), (190, 5, 130, 170)
    for at in ((842, 420), (842, 460), (842, 330)):
        assert near(ask(at), *orange) > 0.85, at
    for at in ((326, 560), (326, 500), (326, 610)):
        assert near(ask(at), *white) > 0.85, at
    assert near(ask((254, 60), (254, 130)), *owl) > 0.7  # one click is not always enough here
    r = ask((842, 420))
    areas = [shapes.area("mask", d) for d in r["sizes"]]
    assert areas == sorted(areas) and 0 <= r["at"] < len(areas)


@sam
def test_a_large_photo_stays_quick(owner, real):
    im, _ = scene(lambda d, c: d.ellipse((300, 180, 520, 400), fill=c))
    b = io.BytesIO()
    Image.open(io.BytesIO(im)).resize((4500, 3000)).save(b, "JPEG", quality=90)
    iid = first(owner, make(owner, files={"a.jpg": b.getvalue()}))
    owner.post(f"/items/{iid}/smart-look")
    t = time.perf_counter()
    d = pick(owner.post(f"/items/{iid}/smart-select", json={"points": [[2050, 1450, 1]]}))
    assert time.perf_counter() - t < 1 and abs(d["w"] - 1100) < 40


def test_the_guess_is_the_whole_object_unless_a_part_is_clear():
    """The numbers are from real photos: the score, how steady the edge is, and the size."""
    def at(*rows):
        found = sorted(({"right": 1, "score": s, "steady": t, "area": a} for s, t, a in rows), key=lambda o: -o["score"])
        return smart.guess(found)["area"]

    assert at((0.25, 0.71, 1), (0.15, 0.55, 7), (0.01, 0.89, 216)) == 216  # the middle of a flower: nothing is sure
    assert at((0.64, 0.98, 3), (0.10, 0.08, 159), (0.13, 0.95, 217)) == 217  # one petal, or the flower
    assert at((0.96, 0.98, 3), (0.97, 0.98, 4), (0.11, 0.12, 18)) == 4  # the sun, not the sky around it
    assert at((0.29, 0.96, 2), (0.58, 0.94, 23), (0.03, 0.77, 245)) == 23  # a second flower: the largest has no clear edge
    assert at((0.95, 0.87, 23), (0.44, 0.32, 54), (0.06, 0.95, 443)) == 23  # a part the model is sure of


def test_without_a_model_it_says_so(owner):
    assert owner.get("/auth/state")["smart"] == {"select": False, "speech": False}
    iid = first(owner, make(owner, files={"a.png": png()}))
    r = owner.post(f"/items/{iid}/smart-select", json={"points": [[3, 3, 1]]}, ok=409)
    assert "not set up" in r.json()["detail"]
    owner.post(f"/items/{iid}/smart-look")
    for bad in ([], [[1, 1, 5]], [[1, 1]], [["x", 1, 1]]):
        owner.post(f"/items/{iid}/smart-select", json={"points": bad}, ok=422)
    v = first(owner, make(owner, "voice", {"a.wav": wav()}, voice_type="speech"))
    owner.post(f"/items/{v}/smart-select", json={"points": [[3, 3, 1]]}, ok=422)
    owner.post(f"/items/{iid}/smart-split", json={}, ok=422)
    assert "not set up" in owner.post(f"/items/{v}/transcribe", json={"a": 0, "b": 0.9}, ok=409).json()["detail"]
    for bad in ({"a": 0.5, "b": 0.2}, {"a": 0, "b": 99}, {"a": 0, "b": 0.5, "language": "English!"}):
        owner.post(f"/items/{v}/transcribe", json=bad, ok=422)


def test_only_people_who_can_see_a_file_can_use_it(owner, team):
    iid = first(owner, make(owner, "voice", {"a.wav": wav()}, voice_type="speech"))
    for what, body in (("smart-split", {}), ("transcribe", {"a": 0, "b": 0.5}), ("smart-select", {"points": [[1, 1, 1]]}), ("smart-look", None)):
        team["Lina"].post(f"/items/{iid}/{what}", json=body, ok=404)
    team["Lina"].get("/smart/models", ok=403)
    team["Lina"].post("/smart/models/whisper-small", ok=403)
    team["Omar"].delete("/smart/models/whisper-small", ok=403)


# ---------------------------------------------------------------- Smart split
RATE = 16000


def talk(parts, seconds, level=0.4, noise=0.003, seed=1):
    """Sound like speech (it wavers) between known moments, over a soft background."""
    rng, t = np.random.default_rng(seed), np.arange(int(seconds * RATE)) / RATE
    x = rng.normal(0, noise, len(t))
    for i, (a, b, *how) in enumerate(parts):
        on = (t >= a) & (t < b)
        x[on] += (how[0] if how else level) * np.sin(2 * np.pi * 170 * t[on]) * (0.7 + 0.3 * np.sin(2 * np.pi * 4 * t[on] + i))
    return x


def parts_of(api, x, **body):
    iid = first(api, make(api, "voice", {"a.wav": wav(x)}, voice_type="speech"))
    return [(p["a"], p["b"]) for p in api.post(f"/items/{iid}/smart-split", json=body)["parts"]]


@pytest.mark.parametrize("noise", [0.0, 0.003, 0.02])
def test_split_finds_every_part(owner, noise):
    want = [(0.5, 1.4), (2.0, 2.3), (3.1, 5.0), (5.6, 6.2)]
    got = parts_of(owner, talk(want, 7, noise=noise))
    assert len(got) == 4
    for (a, b), (c, d) in zip(want, got):
        assert abs(a - c) < 0.06 and abs(b - d) < 0.06


def test_split_follows_its_settings(owner):
    x = talk([(0.5, 1.0), (1.2, 2.0), (3.0, 3.6, 0.012)], 4.5, noise=0.001)
    assert len(parts_of(owner, x, gap=0.1, quiet=0.9)) == 3
    assert len(parts_of(owner, x, gap=0.35, quiet=0.9)) == 2  # the first two are joined
    assert len(parts_of(owner, x, gap=0.35, quiet=0.1)) == 1  # and the soft one is left out


def test_split_with_nothing_to_split(owner):
    assert parts_of(owner, np.random.default_rng(0).normal(0, 0.0005, RATE * 2)) == []
    assert parts_of(owner, np.zeros(RATE * 2)) == []
    t = np.arange(RATE * 2) / RATE
    assert parts_of(owner, 0.4 * np.sin(2 * np.pi * 200 * t)) == [(0.0, 2.0)]


def test_split_one_side_of_a_call(owner):
    x = np.stack([talk([(0.5, 1.5)], 4), talk([(2.2, 3.4)], 4, seed=2)])
    iid = first(owner, make(owner, "voice", {"a.wav": wav(x, channels=2)}, voice_type="speech"))
    at = lambda **b: owner.post(f"/items/{iid}/smart-split", json=b)["parts"]  # noqa: E731
    assert [round(p["a"], 1) for p in at(ch=0)] == [0.5]
    assert [round(p["a"], 1) for p in at(ch=1)] == [2.2]
    assert len(at()) == 2


# ---------------------------------------------------------------- transcription
SAID = ["The owl sat on the old wall and watched the garden.", "Two cats were sleeping under the moon."]


@pytest.fixture(scope="module")
def spoken(tmp_path_factory):
    d = tmp_path_factory.mktemp("say")
    lines = "; ".join(f"$s.SetOutputToWaveFile('{d / f'{i}.wav'}', $f); $s.Speak('{t}')" for i, t in enumerate(SAID))
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                    f"$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); {lines}; $s.Dispose()"], check=True, timeout=60)
    a, b = (sf.read(d / f"{i}.wav", dtype="float32")[0] for i in (0, 1))
    return np.concatenate([a, np.zeros(22050), b]), len(a) / 22050


@ear
def test_words_are_written_down(owner, real, spoken):
    x, end = spoken
    iid = first(owner, make(owner, "voice", {"talk.wav": wav(x, rate=22050)}, voice_type="speech"))
    plain = lambda s: "".join(c for c in s.lower() if c.isalnum() or c == " ").split()  # noqa: E731
    total = len(x) / 22050
    for (a, b), want in zip(((0, end), (end + 0.8, total)), SAID):
        r = owner.post(f"/items/{iid}/transcribe", json={"a": a, "b": b})
        assert plain(r["text"]) == plain(want) and r["language"] == "en" and r["sure"] > 0.4
    assert owner.post(f"/items/{iid}/transcribe", json={"a": end + 0.05, "b": end + 0.7, "language": "en"})["text"] == ""  # silence gives no made-up words


def test_a_checked_transcript_is_no_longer_marked(owner):
    p = make(owner, "voice", {"a.wav": wav()}, voice_type="speech")
    iid, a = first(owner, p), {"uid": "a" * 16, "kind": "seg", "label_id": None, "data": {"a": 0.1, "b": 0.6}, "text": "hello", "source": "smart"}
    owner.put(f"/items/{iid}/labels", json={"rev": 0, "anns": [a]})
    owner.put(f"/items/{iid}/labels", json={"rev": 1, "anns": [{**a, "source": "person"}]})
    assert owner.get(f"/items/{iid}/work")["anns"][0]["source"] == "person"


# ---------------------------------------------------------------- getting models
@pytest.fixture
def shop(monkeypatch, tmp_path):
    """A stand-in for the site the models come from."""
    body, slow = os.urandom(3_000_000), threading.Event()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                for i in range(0, len(body), 100_000):
                    self.wfile.write(body[i : i + 100_000])
                    if slow.is_set():
                        time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, *a):
            pass

    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(smart, "HUB", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    good = hashlib.sha256(body).hexdigest()
    monkeypatch.setattr(smart, "MODELS", {k: smart.Model(k, "select", k, "", "x/y", "1", "MIT", ((f"onnx/{k}.bin", len(body), sha),)) for k, sha in (("good", good), ("bad", "0" * 64))})
    yield slow
    s.shutdown()


def until(api, key, done):
    for _ in range(200):
        m = next(m for m in api.get("/smart/models") if m["key"] == key)
        if done(m):
            return m
        time.sleep(0.05)
    pytest.fail("took too long")


def test_a_model_is_fetched_checked_and_removed(owner, shop, tmp_path):
    owner.post("/smart/models/nope", ok=404)
    owner.post("/smart/models/good")
    until(owner, "good", lambda m: m["ready"])
    assert owner.get("/auth/state")["smart"]["select"]
    owner.delete("/smart/models/good")
    assert not until(owner, "good", lambda m: True)["ready"] and not (tmp_path / "models/good").exists()


def test_a_changed_model_is_thrown_away(owner, shop, tmp_path):
    owner.post("/smart/models/bad")
    m = until(owner, "bad", lambda m: m.get("error"))
    assert "did not match" in m["error"] and not m["ready"]
    assert not list((tmp_path / "models").rglob("*.*"))


def test_a_download_can_be_stopped(owner, shop, tmp_path):
    shop.set()
    owner.post("/smart/models/good")
    until(owner, "good", lambda m: (m.get("progress") or 0) > 0)
    owner.delete("/smart/models/good")
    m = until(owner, "good", lambda m: m.get("progress") is None)
    assert not m["ready"] and not m.get("error")
    time.sleep(0.2)
    assert not list((tmp_path / "models").rglob("*.*"))
