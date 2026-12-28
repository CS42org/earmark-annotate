"""Phase 2: labels, review, comments, agreement, import and export."""
import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image

from apm import shapes
from conftest import make, png, send, wav


def items(api, pid, **q):
    return api.get(f"/projects/{pid}/items", params=q)["items"]


def ann(uid, label, kind="box", data=None, text=None):
    return {"uid": uid + "-000000", "label_id": label, "kind": kind, "data": data if data is not None else {"x": 5, "y": 6, "w": 20, "h": 10}, "text": text}


def put(api, iid, rev, *anns, ok=True):
    return api.put(f"/items/{iid}/labels", json={"rev": rev, "anns": list(anns)}, ok=ok)


@pytest.fixture
def garden(team):
    o = team["Sara"]
    p = make(o)
    o.put(f"/projects/{p['id']}/labels", json=[{"name": "Cat", "color": "#3B8EEA"}, {"name": "Owl", "color": "#8E4EC6"}])
    for g, who in zip(p["groups"], ("Lina", "Yusuf")):
        o.patch(f"/groups/{g['id']}", json={"assignee_id": team[who].id})
    p = o.get(f"/projects/{p['id']}")
    p["cat"], p["owl"] = (x["id"] for x in p["labels"])
    p["ids"] = [i["id"] for i in items(o, p["id"])]
    return p


def test_saving_keeps_who_and_when(team, garden):
    lina, sara = team["Lina"], team["Sara"]
    i = items(lina, garden["id"])[0]["id"]
    assert put(lina, i, 0, ann("a", garden["cat"]), ann("b", garden["owl"])) == {"rev": 1, "status": "progress"}
    put(sara, i, 1, ann("a", garden["cat"]), ann("b", garden["cat"]))
    w = sara.get(f"/items/{i}/work")
    a, b = w["anns"]
    assert (a["created_by"], a["changed_by"]) == (lina.id, None)
    assert b["created_by"] == lina.id and b["changed_by"] not in (None, lina.id) and b["label_id"] == garden["cat"]
    assert [e["kind"] for e in w["events"]] == ["started"]


def test_an_old_copy_cannot_overwrite_a_newer_one(team, garden):
    lina = team["Lina"]
    i = items(lina, garden["id"])[0]["id"]
    put(lina, i, 0, ann("a", garden["cat"]))
    put(team["Sara"], i, 0, ok=409)
    assert len(lina.get(f"/items/{i}/work")["anns"]) == 1


@pytest.mark.parametrize("bad", [
    ann("a", None, data={"x": float("1e9"), "y": 0, "w": 5, "h": 5}), ann("a", None, data={"x": 0, "y": 0, "w": -4, "h": 5}), ann("a", None, data={"x": "0", "y": 0, "w": 4, "h": 5}),
    ann("a", None, "poly", {"pts": [[0, 0], [1, 1]]}), ann("a", None, "seg", {"a": 0, "b": 1}), ann("a", None, "mask", {"x": 0, "y": 0, "w": 4, "h": 4, "rle": [0, 99]}),
    ann("a", None, "mask", {"x": 62, "y": 0, "w": 4, "h": 4, "rle": [0, 16]}), ann("a", 99999), ann("a", None, "key", {"pts": [[1, 1, 7]]}), ann("a", None, "nonsense", {})])
def test_damaged_labels_are_refused(team, garden, bad):
    i = garden["ids"][0]
    r = put(team["Sara"], i, 0, bad, ok=None)
    assert r.status_code in (409, 422), r.text
    w = team["Sara"].get(f"/items/{i}/work")
    assert w["anns"] == [] and w["rev"] == 0  # a refused save leaves nothing behind


def test_shapes_are_kept_inside_the_image(team, garden):
    put(team["Sara"], garden["ids"][0], 0, ann("a", garden["cat"], data={"x": -10, "y": 40, "w": 30, "h": 100}))
    assert team["Sara"].get(f"/items/{garden['ids'][0]}/work")["anns"][0]["data"] == {"x": 0, "y": 40, "w": 20, "h": 8}


def test_nobody_touches_files_that_are_not_theirs(team, garden):
    yusufs = items(team["Yusuf"], garden["id"])[0]["id"]
    for call in (lambda a: a.get(f"/items/{yusufs}/work", ok=404), lambda a: put(a, yusufs, 0, ok=404), lambda a: a.post(f"/items/{yusufs}/finish", ok=404), lambda a: a.post(f"/items/{yusufs}/comments", json={"text": "x"}, ok=404)):
        call(team["Lina"])
    for path in ("review", "agreement", "checks", "export?format=coco", "split"):
        team["Lina"].get(f"/projects/{garden['id']}/{path}", ok=403)
    for path, body in (("split", {}), ("import-labels", {}), ("twice", {"user_id": team["Lina"].id})):
        team["Omar"].post(f"/projects/{garden['id']}/{path}", json=body, ok=403)


def test_review_round_trip(team, garden):
    lina, omar = team["Lina"], team["Omar"]
    i = items(lina, garden["id"])[0]["id"]
    put(lina, i, 0, ann("a", garden["cat"]))
    assert lina.post(f"/items/{i}/finish")["status"] == "review"
    q = omar.get(f"/projects/{garden['id']}/review")
    assert [(x["id"], x["labels"], x["author_id"]) for x in q["items"]] == [(i, 1, lina.id)]
    assert omar.get(f"/items/{i}/work", params={"looking": True})["can_approve"]
    lina.post(f"/items/{i}/verdict", json={"ok": True}, ok=403)
    c = omar.post(f"/items/{i}/comments", json={"text": "Please label the wall too.", "x": 30, "y": 20})
    assert omar.post(f"/items/{i}/verdict", json={"ok": False})["status"] == "progress"
    assert lina.get(f"/items/{i}/work")["comments"][0]["text"] == c["text"]
    lina.patch(f"/comments/{c['id']}", json={"text": "changed"}, ok=403)
    lina.patch(f"/comments/{c['id']}", json={"resolved": True})
    lina.post(f"/items/{i}/finish")
    assert omar.post(f"/items/{i}/verdict", json={"ok": True})["status"] == "done"
    omar.post(f"/items/{i}/verdict", json={"ok": True}, ok=409)
    assert [e["kind"] for e in omar.get(f"/items/{i}/work")["events"]] == ["started", "finished", "opened", "sent_back", "finished", "approved"]
    q = omar.get(f"/projects/{garden['id']}/review")
    assert (q["approved"], q["sent_back"], q["items"]) == (1, 1, [])
    # changing an approved file puts it back in the line; a reviewer's own fix does not
    assert put(lina, i, 1)["status"] == "progress"


def test_a_reviewer_cannot_approve_their_own_work(team, garden):
    omar, i = team["Omar"], garden["ids"][0]
    put(omar, i, 0, ann("a", garden["cat"]))
    omar.post(f"/items/{i}/finish")
    assert not omar.get(f"/items/{i}/work")["can_approve"]
    omar.post(f"/items/{i}/verdict", json={"ok": True}, ok=403)
    team["Sara"].post(f"/items/{i}/verdict", json={"ok": True})


def test_review_can_be_off_and_one_person_needs_none(owner, team, garden):
    owner.patch(f"/projects/{garden['id']}", json={"review": False})
    i = items(team["Lina"], garden["id"])[0]["id"]
    assert team["Lina"].post(f"/items/{i}/finish")["status"] == "done"


def test_alone_there_is_nobody_to_wait_for(owner):
    p = make(owner)
    assert owner.post(f"/items/{items(owner, p['id'])[0]['id']}/finish")["status"] == "done"


def test_second_labeller_is_blind_and_agreement_is_right(team, garden):
    sara, lina, yusuf, omar, pid = team["Sara"], team["Lina"], team["Yusuf"], team["Omar"], garden["id"]
    assert sara.post(f"/projects/{pid}/twice", json={"user_id": yusuf.id, "share": 0.5})["files"] == 3  # Yusuf's own files are never chosen
    mine = [i["id"] for i in items(lina, pid)]
    i = mine[0]
    put(lina, i, 0, ann("a", garden["cat"]), ann("b", garden["owl"], data={"x": 40, "y": 5, "w": 10, "h": 10}))
    lina.post(f"/items/{i}/comments", json={"text": "tricky one"})
    lina.post(f"/items/{i}/finish")
    w = yusuf.get(f"/items/{i}/work")
    assert w["anns"] == [] and w["comments"] == [] and w["events"] == [] and w["turn"] == 2
    assert yusuf.get(f"/items/{i}/work", params={"turn": 1})["anns"] == []  # asking for the other set does not help
    # the first shape overlaps well, the second has another label, and one is extra
    put(yusuf, i, 0, ann("c", garden["cat"], data={"x": 6, "y": 6, "w": 20, "h": 10}), ann("d", garden["cat"], data={"x": 40, "y": 5, "w": 10, "h": 10}))
    assert yusuf.post(f"/items/{i}/finish")["status"] == "done"
    assert lina.get(f"/items/{i}/work")["anns"][0]["uid"].startswith("a")
    g = omar.get(f"/projects/{pid}/agreement")
    assert (g["given"], g["ready"], g["same"], g["all"]) == (3, 1, 1, 3)
    assert len(omar.get(f"/items/{i}/work", params={"turn": 2})["anns"]) == 2
    omar.post(f"/items/{i}/use-second")
    assert {a["created_by"] for a in omar.get(f"/items/{i}/work")["anns"]} == {yusuf.id}


# ---- geometry
def test_masks_survive_the_trip():
    rng = np.random.default_rng(3)
    for _ in range(40):
        m = rng.random((rng.integers(2, 40), rng.integers(2, 40))) > rng.random()
        p = shapes.pack(m)
        assert (p is None) == (not m.any())
        if p:
            assert (shapes.full_mask("mask", p, m.shape[1], m.shape[0]) == m).all()


def test_outlines_follow_the_pixels_exactly():
    rng = np.random.default_rng(4)
    from scipy import ndimage

    for _ in range(40):
        m = ndimage.binary_opening(ndimage.gaussian_filter(rng.random((60, 80)), 3) > 0.5)
        filled = ndimage.binary_fill_holes(m)
        back = np.zeros_like(m)
        for o in shapes.outlines(m, tol=0):
            back |= shapes.full_mask("poly", {"pts": o}, 80, 60)
        assert np.count_nonzero(back != filled) <= 0.03 * max(1, filled.sum())
    ring = np.ones((9, 9), bool)
    ring[3:6, 3:6] = False
    assert shapes.outlines(ring) == [[[0, 0], [9, 0], [9, 9], [0, 9]]] or sorted(map(tuple, shapes.outlines(ring)[0])) == [(0, 0), (0, 9), (9, 0), (9, 9)]
    two = np.array([[1, 0], [0, 1]], bool)
    assert len(shapes.outlines(two)) == 2


# ---- formats
def disc(w=64, h=48, cx=40, cy=24, r=9, hole=0):
    y, x = np.mgrid[:h, :w]
    d = (x - cx) ** 2 + (y - cy) ** 2
    return shapes.pack((d <= r * r) & (d > hole * hole if hole else True))


def fill(o, p, cat, owl):
    i, j = p["ids"][:2]
    put(o, i, 0, ann("box", cat), ann("poly", owl, "poly", {"pts": [[30, 5], [50, 8], [40, 20]]}), ann("mask", cat, "mask", disc()), ann("tag", None, "tag", {}, "Evening"), ann("line", owl, "line", {"pts": [[0, 40], [60, 44]]}),
        ann("key", cat, "key", {"pts": [[10, 10, 2], [12, 20, 1], [0, 0, 0]]}))
    put(o, j, 0, ann("ring", cat, "mask", disc(hole=5)))
    for k in p["ids"]:
        o.post(f"/items/{k}/finish")
        if o.get(f"/items/{k}")["status"] == "review":
            o.post(f"/items/{k}/verdict", json={"ok": True})


def unzip(r):
    return zipfile.ZipFile(io.BytesIO(r.content))


def again(o, z, files, kind="image", **kw):
    """Loads an export into a new project with the same files."""
    p = o.post("/projects", json={"name": "Copy", "kind": kind, **kw})
    r = send(o, p["id"], files | {n.replace("/", "_") if n.endswith("yaml") is False and "labels/" not in n else n: z.read(n) for n in z.namelist() if not n.startswith(("images/", "audio/")) and not n.endswith(".png")})
    o.post(f"/projects/{p['id']}/regroup", json={"mode": "folder"})
    o.patch(f"/projects/{p['id']}", json={"draft": False})
    rep = o.post(f"/projects/{p['id']}/import-labels")
    names = {x["id"]: x["name"] for x in o.get(f"/projects/{p['id']}")["labels"]}
    out = {}
    for i in items(o, p["id"]):
        out[i["name"]] = [(a["kind"], names.get(a["label_id"]), a["data"], a["text"]) for a in o.get(f"/items/{i['id']}/work")["anns"]]
    return rep, out, r


@pytest.fixture
def full(owner):
    files = {f"g/morning/m_{i:03}.png": png() for i in range(6)}
    p = make(owner, files=files)
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "Cat", "color": "#3B8EEA"}, {"name": "Owl, big", "color": "#8E4EC6"}])
    p = owner.get(f"/projects/{p['id']}")
    p["ids"] = [i["id"] for i in items(owner, p["id"])]
    fill(owner, p, *(x["id"] for x in p["labels"]))
    p["raw"] = files
    return p


def get(o, p, fmt, **q):
    return unzip(o.get(f"/projects/{p['id']}/export", params={"format": fmt, **q}))


def test_json_and_csv_bring_everything_back(owner, full):
    for fmt in ("json", "csv"):
        z = get(owner, full, fmt)
        rep, out, _ = again(owner, z, full["raw"])
        want = {a["kind"]: a for a in owner.get(f"/items/{full['ids'][0]}/work")["anns"]}
        got = {a[0]: a for a in reversed(out["m_000.png"])}
        assert rep["problems"] == [] and got["box"][1:3] == ("Cat", want["box"]["data"]) and got["poly"][1:3] == ("Owl, big", want["poly"]["data"])
        assert got["tag"][3] == "Evening" and got["line"][2] == want["line"]["data"] and got["key"][2] == want["key"]["data"]
        if fmt == "json":
            assert got["mask"][2] == want["mask"]["data"]


def test_an_export_from_before_the_new_name_still_opens(owner, full):
    """Until 28 December 2026 the app was called Annotation Pro Max."""
    d, buf = json.loads(get(owner, full, "json").read("labels.json")), io.BytesIO()
    assert d["app"] == "Earmark Annotate"
    with zipfile.ZipFile(buf, "w") as b:
        b.writestr("labels.json", json.dumps(d | {"app": "Annotation Pro Max"}))
    rep, out, _ = again(owner, zipfile.ZipFile(buf), full["raw"])
    assert rep["problems"] == [] and {"box", "poly", "tag"} <= {a[0] for a in out["m_000.png"]}


def test_coco_is_accepted_by_its_own_library(owner, full, tmp_path):
    z = get(owner, full, "coco", files=True)
    raw = z.read("annotations/instances.json")
    d = json.loads(raw)
    assert len(d["images"]) == 6 and len(d["annotations"]) == 5 and all(f"images/{i['file_name']}" in z.namelist() for i in d["images"])
    box = next(a for a in d["annotations"] if a["bbox"] == [5, 6, 20, 10])
    assert box["area"] == 200
    rep, out, _ = again(owner, z, full["raw"])
    kinds = sorted(a[0] for a in out["m_000.png"])
    assert kinds == ["box", "key", "poly", "poly"] and out["m_001.png"][0][0] == "mask"
    ring = owner.get(f"/items/{full['ids'][1]}/work")["anns"][0]["data"]
    assert out["m_001.png"][0][2] == ring  # a mask with a hole comes back exactly
    try:
        from pycocotools.coco import COCO
    except ImportError:
        return pytest.skip("pycocotools is not here")
    (tmp_path / "c.json").write_bytes(raw)
    c = COCO(str(tmp_path / "c.json"))
    for a in c.loadAnns(c.getAnnIds()):
        m = c.annToMask(a) if a["segmentation"] else None
        if a["image_id"] == 2:
            assert (m.astype(bool) == shapes.full_mask("mask", ring, 64, 48)).all()


def test_yolo_boxes_and_outlines(owner, full):
    z = get(owner, full, "yolo", files=True)
    lines = z.read("labels/train/m_000.txt").decode().split("\n")
    assert lines[0] == f"0 {15 / 64:.6f} {11 / 48:.6f} {20 / 64:.6f} {10 / 48:.6f}" and len([x for x in lines if x]) == 3
    assert "1: 'Owl, big'" in z.read("data.yaml").decode() and "images/train/m_000.png" in z.namelist()
    assert z.read("labels/train/m_005.txt") == b""  # an empty file says "nothing here"
    assert "Left out, because this format cannot hold them: 3" in z.read("about.txt").decode()
    rep, out, _ = again(owner, z, full["raw"])
    a = next(a for a in out["m_000.png"] if a[1] == "Owl, big")
    assert rep["problems"] == [] and a[0] == "box" and abs(a[2]["x"] - 30) < 0.02 and abs(a[2]["w"] - 20) < 0.02
    rep, out, _ = again(owner, get(owner, full, "yolo-seg"), full["raw"])
    a = next(a for a in out["m_000.png"] if a[1] == "Owl, big")
    assert a[0] == "poly" and np.allclose(a[2]["pts"], [[30, 5], [50, 8], [40, 20]], atol=0.02)


def test_voc_and_masks(owner, full):
    rep, out, _ = again(owner, get(owner, full, "voc"), full["raw"])
    assert rep["problems"] == [] and out["m_000.png"][0][2] == {"x": 5, "y": 6, "w": 20, "h": 10}
    z = get(owner, full, "masks")
    m = np.asarray(Image.open(io.BytesIO(z.read("masks/m_000.png"))))
    assert m.shape == (48, 64) and m[10, 10] == 1 and m[24, 40] == 1 and m[8, 40] == 2 and m[0, 0] == 0
    assert '2,"Owl, big",#8E4EC6' in z.read("classes.csv").decode()


def test_a_sideways_photo_is_exported_upright(owner):
    ex = Image.Exif()
    ex[274] = 6
    p = make(owner, files={"a.jpg": png(80, 40, fmt="JPEG", exif=ex)})
    i = items(owner, p["id"])[0]
    assert (i["width"], i["height"]) == (40, 80)
    z = get(owner, p, "coco", files=True, only="all")
    im = Image.open(io.BytesIO(z.read("images/a.jpg")))
    assert im.size == (40, 80) and im.getexif().get(274, 1) == 1


def test_same_names_in_two_folders_stay_apart(owner):
    p = make(owner, files={"a/1.png": png(), "b/1.png": png()})
    z = get(owner, p, "coco", files=True, only="all")
    names = [i["file_name"] for i in json.loads(z.read("annotations/instances.json"))["images"]]
    assert len(set(names)) == 2 and all("images/" + n in z.namelist() for n in names)


def test_a_table_cannot_carry_a_formula(owner):
    p = make(owner, files={"a.png": png()})
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "=1+1", "color": "#3B8EEA"}])
    lab = owner.get(f"/projects/{p['id']}")["labels"][0]["id"]
    put(owner, items(owner, p["id"])[0]["id"], 0, ann("a", lab))
    assert ",'=1+1," in get(owner, p, "csv", only="all").read("labels.csv").decode()


def test_import_reports_what_it_could_not_use(owner):
    p = make(owner, files={"a.png": png()})
    send(owner, p["id"], {"a.txt": b"0 0.5 0.5 0.2 0.2\n0 0.5 0.5 0 0\n0 5 5 0 0\n", "ghost.txt": b"0 0.5 0.5 0.2 0.2", "bad.json": b"{oops", "bomb.xml": b"<!DOCTYPE x [<!ENTITY a '" + b"a" * 100 + b"'>]><annotation>&a;</annotation>", "classes.txt": b"Fox\n"})
    r = owner.post(f"/projects/{p['id']}/import-labels")
    assert (r["added"], r["unusable"], r["new_labels"]) == (1, 1, ["Fox"]) and len(r["problems"]) == 3, r["problems"]
    assert "a.txt: line 3 could not be read and was left out." in r["problems"], r["problems"]
    send(owner, p["id"], {"a.txt": b"0 0.5 0.5 0.2 0.2\n", "classes.txt": b"Fox\n"})
    assert owner.post(f"/projects/{p['id']}/import-labels")["repeated"] == 1


VOICE = [("seg", 0, {"a": 0.1, "b": 0.5}, "Did you hear that?"), ("seg", 1, {"a": 0.45, "b": 0.9}, 'I said "yes": owl'), ("seg", 0, {"a": 1.0, "b": 1.4}, None), ("flag", None, {"t": 0.7}, "Door"), ("freq", 1, {"a": 0.2, "b": 0.4, "lo": 300, "hi": 900}, None), ("tag", 0, {}, None)]


def test_voice_formats_come_back(owner):
    files = {"night/clip one.wav": wav(seconds=2)}
    p = make(owner, kind="voice", files=files, voice_type="speech")
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "Speaker A", "color": "#3B8EEA"}, {"name": "Speaker B", "color": "#F5A524"}])
    ids = [x["id"] for x in owner.get(f"/projects/{p['id']}")["labels"]]
    i = items(owner, p["id"])[0]["id"]
    put(owner, i, 0, *(ann(f"v{k}", None if n is None else ids[n], kind, d, t) for k, (kind, n, d, t) in enumerate(VOICE)))
    names = ["Speaker A", "Speaker B"]
    want = [(k, None if n is None else names[n], d, t) for k, n, d, t in VOICE]
    key = lambda a: (a[0], a[2].get("a", a[2].get("t", 0)))  # noqa: E731
    keeps = {"json": want, "csv": want, "audacity": [w for w in want if w[0] != "tag"], "textgrid": [w for w in want if w[0] in ("seg", "flag")], "rttm": [w for w in want if w[0] == "seg"], "srt": [w for w in want if w[0] == "seg"], "vtt": [w for w in want if w[0] == "seg"]}
    for fmt, exp in keeps.items():
        rep, out, _ = again(owner, get(owner, p, fmt, only="all"), files, kind="voice", voice_type="speech")
        assert rep["problems"] == [], fmt
        got = sorted(out["clip one.wav"], key=key)
        if fmt == "rttm":
            exp = [(k, n, d, None) for k, n, d, _ in exp]
        assert [(a[0], a[1], a[3]) for a in got] == [(a[0], a[1], a[3]) for a in sorted(exp, key=key)], fmt
        for a, b in zip(got, sorted(exp, key=key)):
            assert all(abs(a[2][x] - v) < 0.0011 for x, v in b[2].items()), fmt
    grid = get(owner, p, "textgrid", only="all").read("clip one.TextGrid").decode()
    try:
        import parselmouth
        from parselmouth.praat import call
    except ImportError:
        return
    import pathlib
    import tempfile
    f = pathlib.Path(tempfile.mkdtemp()) / "c.TextGrid"
    f.write_text(grid, encoding="utf-8")
    t = parselmouth.read(str(f))
    assert call(t, "Get number of tiers") == 3 and call(t, "Get label of interval", 1, 2) == "Did you hear that?"


def test_dividing_files(owner):
    p = make(owner, files={f"g{g}/{g}_{i}.png": png(16, 16) for g in range(10) for i in range(5)})
    r = owner.post(f"/projects/{p['id']}/split", json={"train": 70, "val": 20, "test": 10})
    assert (r["train"], r["val"], r["test"]) == (35, 10, 5)
    parts = {}
    for i in items(owner, p["id"], limit=100):
        parts.setdefault(i["group_id"], set()).add(i["split"])
    assert all(len(v) == 1 for v in parts.values())
    owner.post(f"/projects/{p['id']}/split", json={"train": 70, "val": 20, "test": 20}, ok=422)
    z = get(owner, p, "yolo", only="all", split=True)
    assert "val: images/val" in z.read("data.yaml").decode() and sum(n.startswith("labels/val/") for n in z.namelist()) == 10


def test_checks_find_real_problems(owner):
    p = make(owner)
    lab = owner.put(f"/projects/{p['id']}/labels", json=[{"name": "Cat", "color": "#3B8EEA"}])[0]["id"]
    ids = [i["id"] for i in items(owner, p["id"])]
    put(owner, ids[0], 0, ann("a", None))
    put(owner, ids[1], 0, ann("a", lab, data={"x": 1, "y": 1, "w": 2, "h": 30}))
    put(owner, ids[2], 0, ann("a", lab), ann("b", lab))
    c = owner.get(f"/projects/{p['id']}/checks")
    assert {f["what"]: f["files"] for f in c["found"]} == {"nolabel": 1, "small": 1, "overlap": 1, "empty": 3, "unfinished": 3}
    owner.get(f"/projects/{p['id']}/export", params={"format": "coco"}, ok=409)


def test_named_points_are_saved_and_checked(owner):
    p = make(owner)
    k = {"points": ["Left ear", "Nose"], "edges": [[0, 1]]}
    assert owner.patch(f"/projects/{p['id']}", json={"skeleton": k})["skeleton"] == k
    assert owner.patch(f"/projects/{p['id']}", json={"name": "Other"})["skeleton"] == k
    owner.patch(f"/projects/{p['id']}", json={"skeleton": {"points": ["a"], "edges": [[0, 3]]}}, ok=422)
    owner.patch(f"/projects/{p['id']}", json={"typo": 1}, ok=422)
    assert owner.patch(f"/projects/{p['id']}", json={"skeleton": None})["skeleton"] is None
