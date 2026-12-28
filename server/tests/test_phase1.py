import io
import os
import zipfile
from datetime import timedelta

import numpy as np
import soundfile as sf
from PIL import Image
from sqlalchemy import select

from apm import config, media
from apm.db import SessionLocal
from apm.models import Item, Login, now
from conftest import PW, Api, make, png, send, wav


# ---- signing in ----
def test_first_run_makes_an_owner_only_once():
    a = Api()
    assert a.get("/auth/state")["setup"] is True
    a.post("/auth/setup", json={"name": "Sara", "password": "short"}, ok=422)
    r = a.post("/auth/setup", json={"name": "  Sara  ", "password": PW})
    assert r["me"]["role"] == "owner" and r["me"]["theme"] == "orange" and len(r["recovery_code"]) == 23
    assert a.get("/auth/state")["me"]["name"] == "Sara"
    Api().post("/auth/setup", json={"name": "Eve", "password": PW}, ok=409)


def test_passwords_are_not_stored_or_returned(owner):
    from apm.models import User
    with SessionLocal() as db:
        assert PW not in db.scalar(select(User.pw))
    assert "pw" not in str(owner.get("/auth/state")) and "scrypt" not in str(owner.get("/people"))


def test_wrong_password_and_slow_down(team):
    a = Api()
    for _ in range(5):
        a.post("/auth/signin", json={"name": "Lina", "password": "nope nope"}, ok=401)
    assert "Try again in" in a.post("/auth/signin", json={"name": "Lina", "password": PW}, ok=429).json()["detail"]
    a.post("/auth/signin", json={"name": "Omar", "password": PW})  # others are not blocked


def test_screen_locks_when_idle_but_background_checks_do_not_count(owner):
    def age(minutes):
        with SessionLocal() as db:
            db.scalar(select(Login)).seen_at = now() - timedelta(minutes=minutes)
            db.commit()
    age(9)
    owner.get("/projects", headers={"x-apm-background": "1"})
    with SessionLocal() as db:
        assert now() - db.scalar(select(Login.seen_at)) > timedelta(minutes=8)
    owner.post("/auth/active")
    with SessionLocal() as db:
        assert now() - db.scalar(select(Login.seen_at)) < timedelta(minutes=1)
    age(11)
    owner.get("/projects", ok=401)


def test_recovery_code_works_once(owner):
    a = Api()
    a.post("/auth/recover", json={"name": "Sara", "code": "AAAAA-BBBBB-CCCCC-DDDDD", "password": "another good one"}, ok=403)
    new = a.post("/auth/recover", json={"name": "Sara", "code": owner.recovery.lower().replace("-", " "), "password": "another good one"})["recovery_code"]
    assert new != owner.recovery
    owner.get("/projects", ok=401)  # old sessions end
    Api().post("/auth/recover", json={"name": "Sara", "code": owner.recovery, "password": "third good one"}, ok=403)
    Api().post("/auth/signin", json={"name": "Sara", "password": "another good one"})


def test_sign_out_ends_the_session(team):
    team["Lina"].post("/auth/signout")
    team["Lina"].get("/projects", ok=401)


# ---- people ----
def test_only_the_owner_manages_people(team):
    for n in ("Omar", "Lina"):
        team[n].post("/people", json={"name": "X", "role": "owner", "password": PW}, ok=403)
        team[n].patch(f"/people/{team['Lina'].id}", json={"role": "owner"}, ok=403)
    team["Sara"].post("/people", json={"name": "LINA", "role": "annotator", "password": PW}, ok=409)
    team["Sara"].post("/people", json={"name": "Z", "role": "boss", "password": PW}, ok=422)


def test_last_owner_is_protected(team):
    me = team["Sara"].get("/auth/state")["me"]["id"]
    team["Sara"].patch(f"/people/{me}", json={"role": "annotator"}, ok=409)
    team["Sara"].patch(f"/people/{me}", json={"active": False}, ok=409)
    team["Sara"].patch(f"/people/{team['Omar'].id}", json={"role": "owner"})
    team["Sara"].patch(f"/people/{me}", json={"role": "annotator"})


def test_new_password_or_removal_signs_the_person_out(team):
    team["Sara"].patch(f"/people/{team['Lina'].id}", json={"password": "brand new one"})
    team["Lina"].get("/projects", ok=401)
    team["Lina"].post("/auth/signin", json={"name": "Lina", "password": "brand new one"})
    team["Sara"].patch(f"/people/{team['Lina'].id}", json={"active": False})
    team["Lina"].get("/projects", ok=401)
    Api().post("/auth/signin", json={"name": "Lina", "password": "brand new one"}, ok=401)
    assert "Lina" not in str(Api().get("/auth/state")["people"])


def test_theme_belongs_to_the_person(team):
    team["Lina"].patch("/me", json={"theme": "night", "match_system": True})
    assert team["Lina"].get("/auth/state")["me"]["theme"] == "night"
    assert team["Sara"].get("/auth/state")["me"]["theme"] == "orange"
    team["Lina"].patch("/me", json={"theme": "pink"}, ok=422)


# ---- protection ----
def test_requests_from_other_sites_are_refused(owner):
    owner.c.headers.pop("x-apm")
    owner.post("/projects", json={"name": "x", "kind": "image"}, ok=403)
    owner.c.headers["x-apm"] = "1"
    owner.get("/projects", headers={"host": "evil.example"}, ok=400)


def test_headers_and_no_escape_from_the_web_folder(owner):
    r = owner.c.get("/api/projects")
    assert r.headers["x-content-type-options"] == "nosniff" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    r = owner.c.get("/..%2f..%2frequirements.txt")
    assert "fastapi" not in r.text


# ---- adding files ----
def test_folders_become_groups(owner):
    p = make(owner)
    assert [(g["name"], g["count"]) for g in p["groups"]] == [("evening", 3), ("morning", 3)]
    assert p["counts"]["all"] == 6 and p["counts"]["todo"] == 6


def test_group_by_date_and_name(owner):
    p = owner.post("/projects", json={"name": "P", "kind": "image"})
    day = 86_400_000
    names = {f"d/{n}": png() for n in ("cat_001.png", "cat_002.png", "owl-9.png", "2024.png")}
    send(owner, p["id"], names, {n: 1_760_000_000_000 + (day if "owl" in n else 0) for n in names})
    g = owner.post(f"/projects/{p['id']}/regroup", json={"mode": "name"})["groups"]
    assert {x["name"]: x["count"] for x in g} == {"cat": 2, "owl": 1, "Numbered files": 1}
    g = owner.post(f"/projects/{p['id']}/regroup", json={"mode": "date"})["groups"]
    assert [x["name"] for x in g] == ["9 October 2025", "10 October 2025"]


def test_same_and_unusable_files_are_reported(owner):
    p = owner.post("/projects", json={"name": "P", "kind": "image"})
    a = png()
    r = send(owner, p["id"], {"a.png": a, "copy.png": a, "broken.png": b"\x89PNG nope", "song.wav": wav(), "note.docx": b"x"})
    assert (r["added"], r["same"]) == (1, 1)
    why = {s["name"]: s["why"] for s in r["skipped"]}
    assert "a recording" in why["song.wav"] and "cannot" not in why["broken.png"] and "note.docx" in why
    files = list((config.PROJECTS_DIR / str(p["id"]) / "files").iterdir())
    assert len(files) == 1, "files that were refused must not stay on the disk"


def test_huge_image_is_refused(owner, monkeypatch):
    monkeypatch.setattr(media.Image, "MAX_IMAGE_PIXELS", 1000)
    p = owner.post("/projects", json={"name": "P", "kind": "image"})
    assert "too large" in send(owner, p["id"], {"big.png": png(200, 200)})["skipped"][0]["why"]


def test_turned_photos_and_tiff_are_shown_upright(owner):
    p = owner.post("/projects", json={"name": "P", "kind": "image"})
    im = Image.new("RGB", (80, 40), "red")
    ex = Image.Exif()
    ex[274] = 6
    ex[306] = "2026:05:04 10:20:30"
    b = io.BytesIO()
    im.save(b, "JPEG", exif=ex)
    t = io.BytesIO()
    Image.fromarray(np.arange(64 * 32, dtype=np.uint16).reshape(32, 64)).save(t, "TIFF")
    send(owner, p["id"], {"turned.jpg": b.getvalue(), "lab.tiff": t.getvalue()})
    items = {i["name"]: i for i in owner.get(f"/projects/{p['id']}/items")["items"]}
    assert (items["turned.jpg"]["width"], items["turned.jpg"]["height"]) == (40, 80)
    assert items["turned.jpg"]["taken_at"].startswith("2026-05-04T10:20")
    r = owner.get(f"/items/{items['lab.tiff']['id']}/file")
    assert r.headers["content-type"] == "image/png"
    a = np.asarray(Image.open(io.BytesIO(r.content)).convert("L"))
    assert a.min() == 0 and a.max() == 255


def test_zip_with_hostile_names_stays_inside(owner):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("../../evil.png", png())
        z.writestr("C:\\Windows\\win.png", png())
        z.writestr("pics/night/owl.png", png())
        z.writestr("__MACOSX/pics/._owl.png", b"junk")
        z.writestr("readme.exe", b"MZ")
    p = owner.post("/projects", json={"name": "P", "kind": "image"})
    r = send(owner, p["id"], {"set.zip": b.getvalue()})
    assert r["added"] == 3 and [s["name"] for s in r["skipped"]] == ["readme.exe"]
    base = config.PROJECTS_DIR / str(p["id"]) / "files"
    assert len(list(base.iterdir())) == 3
    assert not (config.DATA_DIR / "evil.png").exists() and not (config.DATA_DIR.parent / "evil.png").exists()
    with SessionLocal() as db:
        assert all(".." not in x and ":" not in x for x in db.scalars(select(Item.path)))


def test_recordings_in_every_format(owner):
    import av
    x = (np.sin(np.arange(44100 * 2) * 2 * np.pi * 220 / 44100) * 0.4).astype(np.float32)
    files = {"a.wav": wav(x, 44100), "stereo.wav": wav(x[:44100], 44100, channels=2)}
    for ext, codec, fmt in (("mp3", "libmp3lame", "mp3"), ("flac", "flac", "flac"), ("m4a", "aac", "ipod")):
        b = io.BytesIO()
        with av.open(b, "w", format=fmt) as o:
            s = o.add_stream(codec, rate=44100, layout="mono")
            rs = av.AudioResampler(format=s.codec_context.format.name, layout="mono", rate=44100)
            f = av.AudioFrame.from_ndarray(x[None], format="fltp", layout="mono")
            f.rate = 44100
            for g in rs.resample(f) + rs.resample(None):
                o.mux(s.encode(g))
            o.mux(s.encode(None))
        files["x." + ext] = b.getvalue()
    b = io.BytesIO()
    sf.write(b, x, 44100, format="OGG", subtype="VORBIS")
    files["x.ogg"] = b.getvalue()
    p = owner.post("/projects", json={"name": "V", "kind": "voice", "voice_type": "sounds"})
    r = send(owner, p["id"], files | {"quiet.wav": wav(np.zeros(0)), "pic.png": png()})
    assert r["added"] == 6, r
    assert {s["name"] for s in r["skipped"]} == {"quiet.wav", "pic.png"}
    for i in owner.get(f"/projects/{p['id']}/items")["items"]:
        assert abs(i["duration"] - (1 if i["name"] == "stereo.wav" else 2)) < 0.1, i
        assert len(i["peaks"]) == 120 and i["channels"] == (2 if i["name"] == "stereo.wav" else 1)
        r = owner.get(f"/items/{i['id']}/file", headers={"range": "bytes=0-99"}, ok=206)
        assert len(r.content) == 100


def test_adding_files_to_a_finished_project(owner):
    p = make(owner)
    send(owner, p["id"], {"g/morning/new.png": png(), "loose.png": png(), "g/dusk/d.png": png()})
    g = {x["name"]: x["count"] for x in owner.get(f"/projects/{p['id']}")["groups"]}
    assert g["morning"] == 4 and g["dusk"] == 1 and sum(g.values()) == 9


# ---- groups, labels, sharing out ----
def test_group_edits(owner):
    p = make(owner)
    even, morn = p["groups"]
    ids = owner.get(f"/projects/{p['id']}/order", params={"group": even["id"]})
    owner.post(f"/projects/{p['id']}/bulk", json={"ids": ids[:2], "group_id": morn["id"]})
    owner.delete(f"/groups/{even['id']}", ok=409)
    owner.delete(f"/groups/{even['id']}", params={"move_to": morn["id"]})
    assert [(g["name"], g["count"]) for g in owner.get(f"/projects/{p['id']}")["groups"]] == [("morning", 6)]
    other = make(owner, name="Other")
    owner.post(f"/projects/{p['id']}/bulk", json={"ids": ids, "group_id": other["groups"][0]["id"]}, ok=422)


def test_labels(owner):
    p = make(owner)
    r = owner.put(f"/projects/{p['id']}/labels", json=[{"name": "Cat", "color": "#3B8EEA"}, {"name": "Owl", "color": "#8e4ec6"}])
    r = owner.put(f"/projects/{p['id']}/labels", json=[{"id": r[1]["id"], "name": "Owls", "color": "#8E4EC6"}, {"name": "Wall", "color": "#F5A524"}])
    assert [x["name"] for x in r] == ["Owls", "Wall"]
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "A", "color": "#000000"}, {"name": "a", "color": "#000000"}], ok=422)
    owner.put(f"/projects/{p['id']}/labels", json=[{"name": "A", "color": "red;}"}], ok=422)


def test_annotators_only_see_what_they_were_given(team):
    s, lina, yusuf = team["Sara"], team["Lina"], team["Yusuf"]
    p = make(s)
    pid = p["id"]
    assert lina.get("/projects") == []
    lina.get(f"/projects/{pid}", ok=404)
    everything = s.get(f"/projects/{pid}/order")
    lina.get(f"/items/{everything[0]}/file", ok=404)
    s.patch(f"/groups/{p['groups'][0]['id']}", json={"assignee_id": lina.id})
    mine = lina.get(f"/projects/{pid}/order")
    assert len(mine) == 3 and lina.get(f"/projects/{pid}")["counts"]["all"] == 3 and len(lina.get(f"/projects/{pid}")["groups"]) == 1
    lina.get(f"/items/{mine[0]}/file")
    s.post(f"/projects/{pid}/bulk", json={"ids": mine[:1], "assignee_id": yusuf.id})  # one file goes to someone else
    lina.get(f"/items/{mine[0]}/file", ok=404)
    yusuf.get(f"/items/{mine[0]}/thumb")
    assert lina.post(f"/projects/{pid}/bulk", json={"ids": everything, "status": "progress"})["changed"] == 2
    assert team["Omar"].get(f"/projects/{pid}")["counts"]["all"] == 6


def test_annotators_cannot_do_owner_things(team):
    s, lina, omar = team["Sara"], team["Lina"], team["Omar"]
    p = make(s)
    pid, g = p["id"], p["groups"][0]["id"]
    s.patch(f"/groups/{g}", json={"assignee_id": lina.id})
    ids = lina.get(f"/projects/{pid}/order")
    for who in (lina, omar):
        who.post("/projects", json={"name": "x", "kind": "image"}, ok=403)
        who.post(f"/projects/{pid}/delete", json={"name": "Garden"}, ok=403)
        who.post(f"/projects/{pid}/bulk", json={"ids": ids, "assignee_id": who.id}, ok=403)
        who.post(f"/projects/{pid}/remove-files", json={"ids": ids}, ok=403)
        who.put(f"/projects/{pid}/labels", json=[], ok=403)
        who.patch(f"/groups/{g}", json={"name": "x"}, ok=403)
        who.get(f"/projects/{pid}/team", ok=403)
        send(who, pid, {"x.png": png()}, ok=403)
    lina.post(f"/projects/{pid}/bulk", json={"ids": ids, "status": "done"}, ok=403)
    lina.post(f"/projects/{pid}/bulk", json={"ids": ids, "status": "review"})
    omar.post(f"/projects/{pid}/bulk", json={"ids": ids, "status": "done"})


def test_share_evenly_keeps_finished_work(team):
    s = team["Sara"]
    p = make(s, files={f"g/{i:03}.png": png() for i in range(11)})
    pid = p["id"]
    ids = s.get(f"/projects/{pid}/order")
    s.patch(f"/groups/{p['groups'][0]['id']}", json={"assignee_id": team["Yusuf"].id})
    s.post(f"/projects/{pid}/bulk", json={"ids": ids[:1], "status": "review"})
    s.post(f"/projects/{pid}/share", json={"user_ids": [team["Lina"].id, team["Yusuf"].id]})
    w = s.get(f"/projects/{pid}/team")
    assert w["unassigned"] == 0 and w["waiting"] == 1
    assert w["work"][str(team["Lina"].id)]["files"] == 5 and w["work"][str(team["Yusuf"].id)] == {"files": 6, "labelled": 1, "groups": ["g"]}


def test_find_and_filter(owner):
    p = make(owner)
    pid = p["id"]
    assert owner.get(f"/projects/{pid}/items", params={"q": "M_00"})["total"] == 3
    assert owner.get(f"/projects/{pid}/items", params={"q": "%"})["total"] == 0
    ids = owner.get(f"/projects/{pid}/order")
    owner.post(f"/projects/{pid}/bulk", json={"ids": ids[:2], "status": "review"})
    assert owner.get(f"/projects/{pid}/items", params={"status": "review"})["total"] == 2
    r = owner.get(f"/projects/{pid}/items", params={"offset": 4, "limit": 50})
    assert r["total"] == 6 and len(r["items"]) == 2


def test_deleting_removes_files_from_the_disk(owner):
    p = make(owner)
    pid = p["id"]
    ids = owner.get(f"/projects/{pid}/order")
    owner.post(f"/projects/{pid}/remove-files", json={"ids": ids[:1]})
    assert len(os.listdir(config.PROJECTS_DIR / str(pid) / "files")) == 5
    owner.post(f"/projects/{pid}/delete", json={"name": "garden"}, ok=422)
    owner.post(f"/projects/{pid}/delete", json={"name": "Garden"})
    assert not (config.PROJECTS_DIR / str(pid)).exists() and owner.get("/projects") == []


def test_numbers_are_never_reused(owner):
    a = make(owner)
    owner.post(f"/projects/{a['id']}/delete", json={"name": "Garden"})
    assert make(owner)["id"] > a["id"]
