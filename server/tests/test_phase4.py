"""Phase 4: voice health and other sounds."""
import csv
import io
import json
import zipfile

import numpy as np
import pytest
import soundfile as sf
from scipy.signal import lfilter
from sqlalchemy import create_engine, inspect, text

from apm import measure, sample
from test_phase2 import ann, items, put
from test_phase3 import clip, tone

RATE = 44100


def voice(f0, jitter, shimmer, noise, seconds=1.2, rate=RATE, seed=5):
    """Voice periods with a known amount of wobble, sent through a vowel shape."""
    rng = np.random.default_rng(seed)
    x, t = np.zeros(int(seconds * rate)), 0.01
    while t < seconds - 0.01:
        i, part = divmod(t * rate, 1)
        a = 1 + rng.normal(0, shimmer)
        x[int(i)] += a * (1 - part)
        x[int(i) + 1] += a * part
        t += (1 + rng.normal(0, jitter)) / f0
    for hz, w in ((700, 90), (1200, 110), (2500, 160)):
        q = np.exp(-np.pi * w / rate)
        x = lfilter([1], [1, -2 * q * np.cos(2 * np.pi * hz / rate), q * q], x)
    return (0.5 * x / np.abs(x).max() + 0.5 * rng.normal(0, noise, len(x))).clip(-1, 1).astype(np.float32)


def wav(x, rate=RATE):
    b = io.BytesIO()
    sf.write(b, x, rate, format="WAV")
    return b.getvalue()


CASES = {"steady": (200, 0.002, 0.02, 0.002), "rough": (120, 0.01, 0.08, 0.01), "very rough": (220, 0.02, 0.05, 0.03), "noisy": (150, 0.005, 0.03, 0.1), "high": (480, 0.004, 0.03, 0.004), "deep": (85, 0.006, 0.04, 0.004)}


@pytest.mark.parametrize("name", CASES)
def test_measurements_agree_with_praat(name):
    """Praat is the usual tool for this. It is only used here, as a reference, and is not part of the app."""
    parselmouth = pytest.importorskip("parselmouth")
    from parselmouth.praat import call

    x = voice(*CASES[name])
    mine = measure.part(x, RATE)
    s = parselmouth.Sound(x.astype(float), RATE)
    p = s.to_pitch_ac(time_step=0.01, pitch_floor=75, pitch_ceiling=600)
    f, st = p.selected_array["frequency"], p.selected_array["strength"]
    v = f > 0
    pp = call([s, p], "To PointProcess (cc)")
    r = np.clip(st[v], 1e-6, 1 - 1e-6)
    assert abs(mine["pitch"] - f[v].mean()) < 0.3 and abs(mine["low"] - f[v].min()) < 1 and abs(mine["high"] - f[v].max()) < 1
    assert abs(mine["loud"] - s.get_intensity()) < 0.1
    assert abs(mine["hnr"] - (10 * np.log10(r / (1 - r))).mean()) < 0.4
    j, h = 100 * call(pp, "Get jitter (local)", 0, 0, 1e-4, 0.02, 1.3), 100 * call([s, pp], "Get shimmer (local)", 0, 0, 1e-4, 0.02, 1.3, 1.6)
    assert abs(mine["jitter"] - j) < max(0.05, 0.08 * j) and abs(mine["shimmer"] - h) < max(0.3, 0.08 * h), (mine, j, h)


def test_more_wobble_measures_as_more_wobble():
    m = [measure.part(voice(160, j, s, 0.003), RATE) for j, s in ((0.001, 0.01), (0.01, 0.05), (0.025, 0.12))]
    for k in ("jitter", "shimmer"):
        assert m[0][k] < m[1][k] < m[2][k]
    assert m[0]["hnr"] > m[1]["hnr"] > m[2]["hnr"]
    assert abs(m[0]["pitch"] - 160) < 1


def test_no_voice_gives_no_numbers():
    rng = np.random.default_rng(0)
    for x in (np.zeros(RATE, np.float32), rng.normal(0, 0.1, RATE).astype(np.float32), np.zeros(10, np.float32), voice(150, 0, 0, 0)[:900]):
        m = measure.part(x, RATE)
        assert m["pitch"] is None and m["jitter"] is None and m["hnr"] is None
    json.dumps(measure.part(np.zeros(RATE, np.float32), RATE), allow_nan=False)


def test_curves_follow_a_glide(owner):
    x = np.concatenate([np.zeros(8000), 0.6 * sample.held("i", 2, 150, 0.002, 0.02, 0.002, 3, 320), np.zeros(8000)])
    _, i = clip(owner, wav(x, 16000), voice_type="health")
    for _ in range(2):  # the second time it comes from disk
        c = owner.get(f"/items/{i['id']}/curves").json() if hasattr(owner.get(f"/items/{i['id']}/curves"), "json") else owner.get(f"/items/{i['id']}/curves")
        at = lambda t: c["pitch"][int(t / c["step"])]  # noqa: E731
        assert at(0.2) is None and at(2.8) is None
        assert abs(at(1.5) - 150 * (320 / 150) ** 0.5) < 8 and at(0.8) < at(1.2) < at(1.8) < at(2.3)
        loud = np.array(c["loud"])
        assert loud[100:200].min() > loud[:30].max() + 30 and len(loud) == len(c["pitch"]) == 300


def test_measuring_a_part_and_changing_the_range(owner, team):
    x = np.concatenate([voice(150, 0.004, 0.03, 0.002, 1.0), voice(260, 0.004, 0.03, 0.002, 1.0)])
    p, i = clip(owner, wav(x), voice_type="health")
    m = owner.get(f"/items/{i['id']}/measure", params={"a": 0.05, "b": 0.95})
    n = owner.get(f"/items/{i['id']}/measure", params={"a": 1.05, "b": 1.95})
    assert abs(m["pitch"] - 150) < 1 and abs(n["pitch"] - 260) < 1.5
    owner.get(f"/items/{i['id']}/measure", params={"a": 1, "b": 1}, ok=422)
    owner.get(f"/items/{i['id']}/measure", params={"a": 1, "b": 50}, ok=422)
    owner.patch(f"/projects/{p['id']}", json={"pitch": [75, 200]})
    assert owner.get(f"/projects/{p['id']}")["pitch"] == [75, 200]
    assert (owner.get(f"/items/{i['id']}/measure", params={"a": 1.05, "b": 1.95})["pitch"] or 0) < 200
    owner.patch(f"/projects/{p['id']}", json={"pitch": [300, 310]}, ok=422)
    team["Lina"].get(f"/items/{i['id']}/measure", params={"a": 0, "b": 1}, ok=404)
    team["Lina"].get(f"/items/{i['id']}/curves", ok=404)


def test_ratings_and_measurements_are_exported(owner):
    p, i = clip(owner, wav(voice(150, 0.004, 0.03, 0.002, 2.0)), voice_type="health")
    lab = owner.get(f"/projects/{p['id']}")["labels"]
    lab = lab[0]["id"] if lab else None
    put(owner, i["id"], 0, ann("a", lab, "seg", {"a": 0.2, "b": 1.5, "r": {"rough": 2, "breathy": 0}}), ann("b", lab, "flag", {"t": 1.0}, "Pitch break"))
    get = lambda f: zipfile.ZipFile(io.BytesIO(owner.get(f"/projects/{p['id']}/export", params={"format": f, "only": "all"}).content))  # noqa: E731
    rows = list(csv.DictReader(io.StringIO(get("csv").read("labels.csv").decode("utf-8-sig"))))
    seg, flag = rows
    assert (seg["rough"], seg["breathy"], seg["strained"]) == ("2", "0", "") and abs(float(seg["mean pitch hz"]) - 150) < 1 and float(seg["jitter %"]) < 1.5
    assert flag["text"] == "Pitch break" and flag["mean pitch hz"] == ""
    a = json.loads(get("json").read("labels.json"))["files"][0]["annotations"]
    assert a[0]["measured"]["pitch"] == float(seg["mean pitch hz"]) and "measured" not in a[1]


def test_frequency_boxes_in_sound_projects(owner):
    p, i = clip(owner, tone(1000), voice_type="sounds")
    put(owner, i["id"], 0, ann("a", None, "freq", {"a": 0.5, "b": 1.5, "lo": 900, "hi": 1100}))
    z = zipfile.ZipFile(io.BytesIO(owner.get(f"/projects/{p['id']}/export", params={"format": "audacity", "only": "all"}).content))
    t = next(z.read(n).decode() for n in z.namelist() if n.endswith(".txt") and "about" not in n)
    assert "\\\t900" in t
    csv_text = zipfile.ZipFile(io.BytesIO(owner.get(f"/projects/{p['id']}/export", params={"format": "csv", "only": "all"}).content)).read("labels.csv").decode("utf-8-sig")
    assert "mean pitch" not in csv_text and "900" in csv_text


def test_an_older_database_gets_the_new_columns(tmp_path):
    from apm.db import add_new_columns

    e = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    from apm.db import Base

    Base.metadata.create_all(e)
    with e.begin() as c:
        c.execute(text("ALTER TABLE projects DROP COLUMN pitch"))
        c.execute(text("INSERT INTO projects (name, kind, draft, review, keep_groups, created_at, opened_at) VALUES ('Old', 'voice', 0, 1, 1, '2026-01-01', '2026-01-01')"))
    add_new_columns(e)
    assert "pitch" in {x["name"] for x in inspect(e).get_columns("projects")}
    with e.begin() as c:
        assert c.execute(text("SELECT name, pitch FROM projects")).one() == ("Old", None)
