"""Phase 5: augmentation and versions."""
import numpy as np
import pytest
from PIL import Image, ImageDraw
from types import SimpleNamespace as NS

from apm import augment as g, shapes

RED = (230, 30, 30)


def picture(w=400, h=300, box=(60, 80, 90, 60)):
    """A red shape on a grey background, with every kind of label around it."""
    im = Image.new("RGB", (w, h), (90, 90, 90))
    x, y, bw, bh = box
    ImageDraw.Draw(im).rectangle((x, y, x + bw - 1, y + bh - 1), fill=RED)
    pts = [[x, y], [x + bw, y], [x + bw, y + bh], [x, y + bh]]
    m = np.zeros((h, w), bool)
    m[y : y + bh, x : x + bw] = True
    return g.Picture(im, [g.Ann("a", "box", 1, {"x": x, "y": y, "w": bw, "h": bh}), g.Ann("b", "poly", 1, {"pts": pts}), g.Ann("c", "mask", 2, shapes.pack(m)), g.Ann("d", "key", 1, {"pts": [[x, y, 2], [x + bw, y + bh, 1]]}),
                          g.Ann("e", "line", None, {"pts": [[x, y], [x + bw, y + bh]]}), g.Ann("f", "tag", None, {}, "outside")])


def red(im):
    a = np.asarray(im).astype(int)
    return (a[..., 0] > 160) & (a[..., 1] < 80)


@pytest.mark.parametrize("steps", [{"flip": 100}, {"flipv": 100}, {"rotate": 30}, {"slant": 15}, {"zoom": 30}, {"flip": 100, "rotate": 20, "zoom": 20, "slant": 8}])
def test_labels_land_exactly_on_the_changed_shape(steps):
    for seed in range(12):
        p = picture()
        q = g.image_copy(p, steps, g.rng_for(seed, "k", 1), g.Rules())
        seen, got = red(q.im), {a.kind: a for a in q.anns}
        if seen.sum() < 0.5 * 90 * 60:
            continue
        for k in ("mask", "poly"):
            m = shapes.full_mask(k, got[k].data, 400, 300)
            assert (m & seen).sum() / (m | seen).sum() > 0.96, (steps, seed, k)
        ys, xs = np.nonzero(seen)
        b = got["box"].data
        assert np.abs(np.array([b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]]) - [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]).max() < 2.6
        assert got["tag"].text == "outside"
        assert len(p.anns) == 6 and p.anns[0].data == {"x": 60, "y": 80, "w": 90, "h": 60}  # the original is untouched


def test_the_same_seed_gives_the_same_copy():
    s = {"flip": 50, "rotate": 10, "noise": 10, "cutout": 5, "light": 40, "motion": 6, "hue": 20}
    a, b, c = (g.image_copy(picture(), s, g.rng_for(7, k, 1), g.Rules()) for k in ("x", "x", "y"))
    assert np.array_equal(np.asarray(a.im), np.asarray(b.im)) and [q.data for q in a.anns] == [q.data for q in b.anns]
    assert not np.array_equal(np.asarray(a.im), np.asarray(c.im))


def test_every_copy_is_changed_and_strengths_stay_in_range():
    steps = {k: v[1] for k, v in g.IMAGE_STEPS.items()}
    n = {k: 0 for k in steps}
    for i in range(600):
        use = g.draw("image", steps, g.rng_for(1, str(i), 0))
        assert use
        for k, v in use.items():
            n[k] += 1
            assert v == 1 if g.IMAGE_STEPS[k][0] == "chance" else 0 < v <= steps[k]
    assert 0.42 < n["flip"] / 600 < 0.58 and 0.09 < n["grey"] / 600 < 0.21
    assert all(g.draw("image", {"flip": 5}, g.rng_for(1, str(i), 0)) for i in range(50))


def test_left_and_right_trade_places_when_flipped():
    labels = [NS(id=1, name="Left hand"), NS(id=2, name="Right hand"), NS(id=3, name="Cat")]
    sk = {"points": ["Left ear", "Right ear", "Nose"], "edges": []}
    swap, order, alone = g.side_swaps(labels, sk)
    assert swap == {1: 2, 2: 1} and order == [1, 0, 2] and not alone
    p = g.Picture(Image.new("RGB", (100, 50)), [g.Ann("a", "box", 1, {"x": 10, "y": 10, "w": 20, "h": 20}), g.Ann("b", "key", 3, {"pts": [[20, 10, 2], [60, 10, 1], [40, 20, 2]]})])
    q = g.image_copy(p, {"flip": 100}, g.rng_for(0, "a", 0), g.Rules(swap, order))
    assert q.anns[0].label_id == 2 and q.anns[0].data["x"] == 70
    assert q.anns[1].data["pts"] == [[40, 10, 1], [80, 10, 2], [60, 20, 2]]
    assert g.other_side("LEFT_ear") == "RIGHT_ear" and g.other_side("Bright cat") is None and g.other_side("الأذن اليمنى") == "الأذن اليسرى" and g.other_side("Leftover") is None


def test_labels_that_leave_or_are_covered_are_dropped():
    m = np.array([[1.0, 0, -140], [0, 1, 0]])
    p = picture()
    assert all(g.move_image_label(a, m, (400, 300), (400, 300)) is None for a in p.anns if a.kind in ("box", "poly", "mask"))
    half = g.move_image_label(p.anns[0], np.array([[1.0, 0, -100], [0, 1, 0]]), (400, 300), (400, 300))
    assert half.data == {"x": 0, "y": 80, "w": 50, "h": 60}
    assert g.hidden(p.anns[0], [(50, 70, 160, 150)], 400, 300) and not g.hidden(p.anns[0], [(50, 70, 80, 150)], 400, 300)
    line = g.clip_line(np.array([[-50.0, 50], [50, 50], [50, -50], [90, 20]]), 100, 100)
    assert line.tolist() == [[0, 50], [50, 50], [50, 0]]


def test_a_mosaic_keeps_every_picture_labelled():
    four = [picture(400, 300), picture(300, 300, (100, 100, 60, 60)), picture(200, 400, (50, 150, 90, 90)), picture(640, 480, (200, 150, 200, 180))]
    for seed in range(6):
        q = g.mosaic(four, 400, 300, g.rng_for(seed, "m", 0))
        seen, m = red(q.im), np.zeros((300, 400), bool)
        for a in q.anns:
            if a.kind == "mask":
                m |= shapes.full_mask("mask", a.data, 400, 300)
        extra = seen & ~m  # only slivers that were too small to keep may be unlabelled
        assert (m & ~seen).sum() < 0.05 * m.sum() + 30 and extra.sum() < 0.3 * seen.sum() + 200
        assert len({a.uid for a in q.anns}) == len(q.anns)


# ---- voice
R = 16000


def beep(marks=((0.6, 0.9, 700), (1.4, 1.9, 1100)), seconds=2.5, ch=1):
    x = np.zeros(int(seconds * R), np.float32)
    t = np.arange(len(x)) / R
    for a, b, f in marks:
        on = (t >= a) & (t < b)
        x[on] = 0.4 * np.sin(2 * np.pi * f * t[on])
    anns = [g.Ann(str(i), "seg", 1, {"a": a, "b": b}, f"word {i}") for i, (a, b, _) in enumerate(marks)] + [g.Ann("f", "freq", 1, {"a": marks[0][0], "b": marks[0][1], "lo": 650, "hi": 750}), g.Ann("m", "flag", None, {"t": marks[1][0]}, "start")]
    return g.Clip(np.repeat(x[None], ch, 0), R, anns)


def sounding(c, a, b):
    """The part near a and b that is loud."""
    x = np.abs(c.x[0])
    e = np.convolve(x, np.ones(160) / 160, "same")
    i = np.flatnonzero(e > 0.35 * e.max()) / c.rate
    return i[(i > a - 0.12) & (i < b + 0.12)][[0, -1]]


@pytest.mark.parametrize("steps", [{"speed": 30}, {"pitch": 6}, {"shift": 0.5}, {"speed": 20, "pitch": 4, "shift": 0.3}])
@pytest.mark.parametrize("ch", [1, 2])
def test_segments_follow_the_sound(steps, ch):
    for seed in range(8):
        c = g.voice_copy(beep(ch=ch), steps, g.rng_for(seed, "v", 0))
        assert c.x.shape[0] == ch
        for a in c.anns:
            if a.kind == "seg":
                i, j = sounding(c, a.data["a"], a.data["b"])
                assert abs(i - a.data["a"]) < 0.02 and abs(j - a.data["b"]) < 0.02, (steps, seed, i, j, a.data)
        box = next((a for a in c.anns if a.kind == "freq"), None)
        if box:
            i, j = int((box.data["a"] + 0.05) * R), int((box.data["b"] - 0.05) * R)
            s = np.abs(np.fft.rfft(c.x[0, i:j] * np.hanning(j - i)))
            assert box.data["lo"] <= s.argmax() * R / (j - i) <= box.data["hi"]


def test_changing_speed_and_pitch_changes_only_that():
    from apm import measure, sample

    x = np.float32(0.6 * sample.held("a", 2, 180, 0.004, 0.03, 0.002, 1))[None]
    slow = g.stretch(x, R, 0.8)
    a, b = measure.part(x[0], R), measure.part(slow[0], R)
    assert abs(slow.shape[1] / x.shape[1] - 1.25) < 0.001 and abs(a["pitch"] - b["pitch"]) < 1.5 and b["hnr"] > a["hnr"] - 6
    for seed in range(4):
        c = g.voice_copy(g.Clip(x, R, []), {"pitch": 4}, g.rng_for(seed, "p", 0))
        r = measure.part(c.x[0], R)["pitch"] / a["pitch"]
        assert c.x.shape == x.shape and 1.05 < max(r, 1 / r) < 2 ** (4 / 12) * 1.01


def test_other_voice_changes_keep_the_times():
    src = beep()
    for k in ("noise", "echo", "volume", "phone", "gaps", "bands"):
        c = g.voice_copy(src, {k: g.VOICE_STEPS[k][3]}, g.rng_for(3, k, 0))
        assert c.x.shape == src.x.shape and [a.data for a in c.anns if a.kind == "seg"] == [a.data for a in src.anns if a.kind == "seg"], k
        assert np.isfinite(c.x).all() and np.abs(c.x).max() <= 1 and not np.array_equal(c.x, src.x), k
    loud = g.voice_copy(src, {"noise": 100}, g.rng_for(3, "n", 0)).x[0, :8000].std()
    assert 0.005 < loud < 0.2


def test_advice():
    cat, left, right, red_ = NS(id=1, name="Cat"), NS(id=2, name="Left ear"), NS(id=3, name="Right ear"), NS(id=4, name="Red light")
    say = lambda *a, **k: [(x["ok"], x["title"]) for x in g.advice(*a, **k)]  # noqa: E731
    assert say("image", None, {"flip": 50}, [cat], None, []) == [(True, "Flipping is safe here")]
    assert say("image", None, {"flip": 50}, [left], None, []) == [(False, "Flipping can make labels wrong")]
    assert say("image", None, {"flip": 50}, [left, right], None, []) == [(True, "Left and right trade places")]
    assert say("image", None, {"flip": 50}, [cat], None, ["left turn"])[0][0] is False
    assert say("image", None, {"hue": 20}, [red_], None, [])[0][0] is False and say("image", None, {"hue": 20}, [cat], None, []) == []
    assert say("voice", "health", {"pitch": 2, "noise": 40}, [], None, []) == [(False, "Pitch and speed can make labels wrong"), (False, "These changes affect measurements")]
    assert say("voice", "speech", {"speed": 10}, [], None, []) == [(True, "These changes are safe here")]
    assert say("image", None, {}, [], None, [])[0][0] is False


def test_recipes_are_checked():
    assert g.clean_recipe("image", {"flip": 50}) == {"flip": 50}
    for bad in ({"flip": 500}, {"nope": 1}, {"flip": True}, {"rotate": "10"}):
        with pytest.raises(ValueError):
            g.clean_recipe("image", bad)


# ---- preview and versions
import csv  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402
import zipfile  # noqa: E402

import soundfile as sf  # noqa: E402

from test_phase2 import ann, items, make, put  # noqa: E402
from test_phase3 import tone  # noqa: E402


def photo(n, w=320, h=240):
    im = Image.new("RGB", (w, h), (60 + n * 9, 90, 90))
    ImageDraw.Draw(im).rectangle((40 + n * 8, 60, 119 + n * 8, 139), fill=RED)
    b = io.BytesIO()
    im.save(b, "PNG" if n % 2 else "JPEG", quality=97)
    return b.getvalue()


def wait(api, v):
    for _ in range(400):
        got = api.get(f"/versions/{v['id']}")
        if got["status"] != "making":
            return got
        time.sleep(0.03)
    raise AssertionError("the version never finished")


@pytest.fixture
def photos(owner):
    p = make(owner, files={f"p{n}.{'png' if n % 2 else 'jpg'}": photo(n) for n in range(10)})
    owner.patch(f"/projects/{p['id']}", json={"keep_groups": False})
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "Block", "color": "#3B8EEA"}])
    p = owner.get(f"/projects/{p['id']}")
    p["label"] = p["labels"][0]["id"]
    for i in items(owner, p["id"]):
        n = int(i["name"][1])
        put(owner, i["id"], 0, ann("a", p["label"], "box", {"x": 40 + n * 8, "y": 60, "w": 80, "h": 80}))
        owner.post(f"/items/{i['id']}/finish")
    owner.post(f"/projects/{p['id']}/split", json={"train": 60, "val": 20, "test": 20})
    return p


def unzip(api, v, fmt, **q):
    return zipfile.ZipFile(io.BytesIO(api.get(f"/versions/{v['id']}/export", params={"format": fmt, **q}).content))


def test_a_version_copies_training_files_only(owner, photos):
    pid = photos["id"]
    o = owner.get(f"/projects/{pid}/augment")
    assert o["files"]["done"] == {"train": 6, "val": 2, "test": 2} and o["files"]["divided"] and o["next"] == 1
    v = wait(owner, owner.post(f"/projects/{pid}/versions", json={"steps": {"flip": 100, "rotate": 10}, "copies": 2, "seed": 5}))
    assert v["status"] == "ready" and v["number"] == 1 and v["by"] == "Sara", v
    assert {k: v["counts"][k] for k in ("originals", "copies", "val", "test")} == {"originals": 6, "copies": 12, "val": 2, "test": 2}
    z = unzip(owner, v, "coco")
    names = [n for n in z.namelist() if n.startswith("images/")]
    assert len(names) == 22 and sum("/train/" in n for n in names) == 18 and all("/train/" in n for n in names if "_copy" in n)
    d = json.loads(z.read("annotations/instances_train.json"))
    assert len(d["images"]) == 18
    for im in d["images"]:  # every box still sits on the red block
        pic = Image.open(io.BytesIO(z.read("images/train/" + im["file_name"]))).convert("RGB")
        assert pic.size == (im["width"], im["height"])
        ys, xs = np.nonzero(red(pic))
        x, y, w, h = next(a["bbox"] for a in d["annotations"] if a["image_id"] == im["id"])
        assert np.abs(np.array([x, y, x + w, y + h]) - [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]).max() < 3.5
    y = unzip(owner, v, "yolo")
    assert sum(n.startswith("labels/train/") for n in y.namelist()) == 18 and len(unzip(owner, v, "json", files=False).namelist()) == 2


def test_a_version_never_changes_and_can_be_repeated(owner, photos):
    pid, recipe = photos["id"], {"steps": {"flip": 50, "noise": 8, "mosaic": 60}, "copies": 1, "seed": 11}
    a = wait(owner, owner.post(f"/projects/{pid}/versions", json=recipe))
    first = unzip(owner, a, "json")
    for i in items(owner, pid)[:3]:
        put(owner, i["id"], 1)
    owner.post(f"/projects/{pid}/remove-files", json={"ids": [items(owner, pid)[5]["id"]]})
    again = unzip(owner, a, "json")
    assert first.read("labels.json") == again.read("labels.json") and len(first.namelist()) == len(again.namelist())
    assert owner.get(f"/projects/{pid}/augment")["next"] == 2


def test_the_same_recipe_gives_the_same_pictures(owner, photos):
    pid, recipe = photos["id"], {"steps": {"flip": 50, "noise": 8, "cutout": 4}, "copies": 1, "seed": 11}
    z = [unzip(owner, wait(owner, owner.post(f"/projects/{pid}/versions", json=recipe)), "voc") for _ in range(2)]
    files = [n for n in z[0].namelist() if "_copy" in n]
    assert len(files) == 12 and all(z[0].read(n) == z[1].read(n) for n in files)


def test_versions_need_the_right_person_and_a_sound_recipe(owner, team, photos):
    pid = photos["id"]
    for who, code in (("Lina", (403, 404)), ("Omar", (403,))):
        if who in team:
            assert team[who].post(f"/projects/{pid}/versions", json={"steps": {"flip": 50}}, ok=None).status_code in code
    for bad in ({"steps": {"nope": 1}}, {"steps": {"flip": 900}}, {"steps": {"flip": 50}, "copies": 99}):
        owner.post(f"/projects/{pid}/versions", json=bad, ok=422)
    v = wait(owner, owner.post(f"/projects/{pid}/versions", json={"steps": {}, "copies": 3, "only": "all"}))
    assert v["counts"]["copies"] == 0  # nothing turned on: a frozen copy of the originals
    owner.get(f"/versions/{v['id']}/export", params={"format": "nonsense"}, ok=422)
    owner.delete(f"/versions/{v['id']}")
    owner.get(f"/versions/{v['id']}", ok=404)
    from apm import config

    assert not (config.PROJECTS_DIR / str(pid) / "versions" / str(v["id"])).exists()


def test_a_preview_shows_moved_labels(owner, photos):
    r = owner.post(f"/projects/{photos['id']}/augment/preview", json={"steps": {"flip": 100}, "seed": 3})
    assert r["advice"][0]["ok"] and len(r["copies"]) == 4 and r["original"]["w"] == 320
    x = r["original"]["anns"][0]["data"]
    assert abs(r["copies"][0]["anns"][0]["data"]["x"] - (320 - x["x"] - 80)) < 1 and r["copies"][0]["src"].startswith("data:image/jpeg")
    other = owner.post(f"/projects/{photos['id']}/augment/preview", json={"steps": {"flip": 100}, "look": 1})
    assert other["item"]["id"] != r["item"]["id"]
    assert owner.post(f"/projects/{photos['id']}/augment/preview", json={"steps": {}})["copies"] == []


def test_voice_versions(owner):
    p = make(owner, kind="voice", voice_type="health", files={f"v{n}.wav": tone(600 + n * 50, start=0.5, stop=1.5, seconds=2 + n / 10) for n in range(3)} | {"stereo.flac": tone(500, ch=2, right=900, fmt="FLAC")})
    for i in items(owner, p["id"]):
        put(owner, i["id"], 0, ann("a", None, "seg", {"a": 0.5, "b": 1.5}), ann("b", None, "flag", {"t": 1.0}, "middle"))
    r = owner.post(f"/projects/{p['id']}/augment/preview", json={"steps": {"speed": 20}})
    assert not r["advice"][0]["ok"] and len(r["copies"]) == 4 and r["copies"][0]["seconds"] != r["original"]["seconds"]
    v = wait(owner, owner.post(f"/projects/{p['id']}/versions", json={"steps": {"speed": 20, "noise": 20}, "copies": 2, "only": "all"}))
    assert v["status"] == "ready" and v["counts"]["copies"] == 8, v
    z = unzip(owner, v, "csv")
    rows = list(csv.DictReader(io.StringIO(z.read("labels.csv").decode("utf-8-sig"))))
    assert len(rows) == 24 and all(q["mean pitch hz"] for q in rows if q["end"] and "stereo" not in q["file"])
    for q in rows:
        if q["end"] and "copy" in q["file"] and "stereo" not in q["file"]:
            x, rate = sf.read(io.BytesIO(z.read("audio/" + q["file"])))
            loud = np.flatnonzero(np.convolve(np.abs(x), np.ones(160) / 160, "same") > 0.12) / rate
            assert abs(loud[0] - float(q["start"])) < 0.03 and abs(loud[-1] - float(q["end"])) < 0.03, q
    x, _ = sf.read(io.BytesIO(z.read("audio/stereo_copy1.wav")))
    assert x.ndim == 2


def test_an_unfinished_version_is_marked_when_the_app_starts(owner, photos):
    from apm.db import SessionLocal
    from apm.models import Version
    from apm.routers import augment

    with SessionLocal() as db:
        db.add(Version(project_id=photos["id"], number=9, recipe={}, counts={}))
        db.commit()
    augment.tidy()
    assert owner.get(f"/projects/{photos['id']}/augment")["versions"][0]["status"] == "failed"
