"""Bring your own AI: keys, estimates, suggestions, checking labels, and comparing with a sample."""
import io
import json
import threading
import time
from datetime import date

import pytest
from conftest import ROOT, make, wav
from fake_ai import KEYS, Fake
from PIL import Image, ImageDraw

from apm import db as dbm
from apm.ai import base, claude, others, prices
from apm.ai import run as worker
from apm.models import AiRun, Annotation, Project

ALL = ("claude", "openai", "gemini", "local")
SIZES = [(640, 480), (3000, 2000), (900, 1600), (4200, 1000)]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(claude, "URL", f.url + "/claude")
    monkeypatch.setattr(others.OpenAI, "URL", f.url + "/openai")
    monkeypatch.setattr(others.Gemini, "URL", f.url + "/gemini")
    monkeypatch.setattr(base, "pause", lambda s: None)
    yield f
    worker.halt()
    for _ in range(300):
        if not worker._stop:
            break
        time.sleep(0.03)
    f.server.shutdown()
    assert f.problems == []


def link(api, f, service="claude"):
    return api.put(f"/ai/{service}", json={"url": f.url} if service == "local" else {"key": KEYS[service]})


def scene(k, size, **save):
    """A picture with a cat (red) and an owl (blue), and where they are."""
    w, h = size
    im = Image.new("RGB", size, (200 - 25 * k, 225, 150 + 20 * k))
    cat = {"label": "Cat", "x": round(w * (0.1 + 0.05 * k)), "y": round(h * 0.2), "w": round(w * 0.3), "h": round(h * 0.5)}
    owl = {"label": "Owl", "x": round(w * 0.65), "y": round(h * (0.1 + 0.08 * k)), "w": round(w * 0.2), "h": round(h * 0.35)}
    d = ImageDraw.Draw(im)
    for o, c in ((cat, (210, 60, 40)), (owl, (50, 70, 210))):
        d.rectangle([o["x"], o["y"], o["x"] + o["w"], o["y"] + o["h"]], fill=c)
    b = io.BytesIO()
    im.save(b, "PNG", **save)
    return b.getvalue(), [cat, owl]


def set_labels(api, p, names):
    api.put(f"/projects/{p['id']}/labels", json=[{"name": n, "color": c} for n, c in zip(names, ("#3B8EEA", "#8E4EC6"))])


def album(api, f, names=("Cat", "Owl"), n=4):
    files, truth = {}, {}
    for k in range(n):
        raw, objects = scene(k, SIZES[k % 4])
        files[f"p{k}.png"], truth[f"p{k}.png"] = raw, objects
        f.learn(raw, objects)
    p = make(api, files=files)
    set_labels(api, p, names)
    p = api.get(f"/projects/{p['id']}")
    ids = {i["name"]: i["id"] for i in api.get(f"/projects/{p['id']}/items")["items"]}
    return p, ids, truth, {x["name"]: x["id"] for x in p["labels"]}


def box(uid, lab, o, grow=0.0, **kw):
    dx, dy = o["w"] * grow, o["h"] * grow
    return {"uid": uid, "kind": "box", "label_id": lab, "data": {"x": max(0, o["x"] - dx), "y": max(0, o["y"] - dy), "w": o["w"] + 2 * dx, "h": o["h"] + 2 * dy}} | kw


def put(api, iid, anns, finish=True):
    api.put(f"/items/{iid}/labels", json={"rev": api.get(f"/items/{iid}/work")["rev"], "anns": anns})
    if finish:
        api.post(f"/items/{iid}/finish")


def go(api, pid, mode, ok=True, **kw):
    r = api.post(f"/projects/{pid}/ai/runs", json={"mode": mode, **kw}, ok=ok)
    return wait(api, r["id"]) if ok is True else r


def wait(api, rid):
    for _ in range(400):
        r = api.get(f"/ai/runs/{rid}")
        if r["state"] != "working":
            return r
        time.sleep(0.03)
    raise AssertionError("the run never ended")


def anns(api, iid):
    return api.get(f"/items/{iid}/work")["anns"]


# ---- keys
@pytest.mark.parametrize("service", ALL)
def test_connecting_lists_only_models_that_can_be_used(owner, fake, service):
    r = link(owner, fake, service)
    m = r["mine"][0]
    assert m["active"] and [x["id"] for x in m["models"]] == {"claude": ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-4-5"], "openai": ["gpt-6.3-astra", "gpt-5.6-terra"], "gemini": ["gemini-helium", "gemini-3.5-flash-lite"], "local": ["looker:9b", "words-only:7b"]}[service]
    assert m["model"] == {"claude": "claude-opus-5-6", "openai": "gpt-6.3-astra", "gemini": "gemini-helium", "local": "looker:9b"}[service]
    assert fake.seen == []  # connecting asks nothing that costs money


def test_a_key_is_encrypted_and_never_shown_again(team, fake):
    r = link(team["Lina"], fake)
    assert KEYS["claude"] not in str(r) and r["mine"][0]["tail"] == "0001"
    assert KEYS["claude"] not in str(team["Lina"].get("/ai")) and team["Sara"].get("/ai")["mine"] == []
    with dbm.engine.connect() as c:
        stored = c.exec_driver_sql("select secret from ai_keys").fetchone()[0]
    assert KEYS["claude"] not in stored and len(stored) > 50
    for f in ROOT.glob("annotation.db*"):
        assert KEYS["claude"].encode() not in f.read_bytes()


def test_a_wrong_key_is_refused_and_not_kept(owner, fake):
    r = owner.put("/ai/claude", json={"key": "wrong-key-123456"}, ok=422)
    assert r.json()["detail"] == "Claude did not accept this key." and owner.get("/ai")["mine"] == []
    owner.put("/ai/claude", json={"key": "with space inside"}, ok=422)
    owner.put("/ai/claude", json={}, ok=404)
    owner.put("/ai/nobody", json={"key": KEYS["claude"]}, ok=404)


def test_choosing_a_service_and_a_model(owner, fake):
    link(owner, fake)
    link(owner, fake, "openai")
    on = lambda: [m["id"] for m in owner.get("/ai")["mine"] if m["active"]]  # noqa: E731
    assert on() == ["openai"]
    owner.put("/ai/claude", json={"active": True, "model": "claude-sonnet-5-6"})
    assert on() == ["claude"] and owner.get("/ai")["mine"][0]["model"] == "claude-sonnet-5-6"
    owner.put("/ai/claude", json={"model": "claude-made-up"}, ok=422)
    owner.delete("/ai/claude")
    assert on() == ["openai"]
    owner.put("/ai/claude", json={"model": "claude-sonnet-5-6"}, ok=404)


def test_only_the_owner_sets_the_local_address_and_all_may_use_it(team, fake):
    team["Lina"].put("/ai/local", json={}, ok=409)
    team["Lina"].put("/ai/local", json={"url": fake.url}, ok=403)
    for bad in ("file:///etc/passwd", "http://a:b@127.0.0.1", "127.0.0.1:11434", "http://127.0.0.1:99999", "http://127.0.0.1/x?y=1"):
        team["Sara"].put("/ai/local", json={"url": bad}, ok=422)


def test_shared_local_model(team, fake):
    team["Sara"].put("/ai/local", json={"url": fake.url + "/"})
    assert team["Lina"].get("/ai")["local_ready"]
    assert team["Lina"].put("/ai/local", json={})["mine"][0]["url"] == fake.url


def test_the_unlocking_file_can_live_elsewhere(owner, fake, monkeypatch, tmp_path):
    from apm import config

    link(owner, fake)
    monkeypatch.setattr(config, "SECRET_FILE", tmp_path / "other.key")
    assert owner.get("/ai")["mine"][0]["lost"]
    p, *_ = album(owner, fake, n=1)
    assert "Paste it again" in owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"}, ok=409).json()["detail"]


# ---- suggesting
@pytest.mark.parametrize("service", ALL)
def test_suggested_boxes_land_exactly_where_things_are(owner, fake, service):
    link(owner, fake, service)
    p, ids, truth, lab = album(owner, fake)
    r = go(owner, p["id"], "suggest")
    assert (r["state"], r["finished"], r["done"], r["bad"]) == ("done", 4, 4, 0)
    for name, iid in ids.items():
        got = {s["ann"]["label_id"]: s["ann"]["data"] for s in owner.get(f"/items/{iid}/suggestions")}
        w, h = SIZES[int(name[1])]
        step = max(w, h) / 1000 if service in ("gemini", "local") else max(w / claude.size("claude-opus-5-6", w, h)[0], 1.5)
        for o in truth[name]:
            g = got[lab[o["label"]]]
            assert all(abs(g[k] - o[k]) <= 1.1 * step + 0.5 for k in "xywh"), (name, g, o)
        assert anns(owner, iid) == []  # nothing counts until a person accepts it
    assert owner.get(f"/projects/{p['id']}")["counts"]["todo"] == 4
    assert owner.get(f"/projects/{p['id']}/ai")["counts"]["suggested"] == 4 and len(owner.get(f"/projects/{p['id']}/order", params={"status": "suggested"})) == 4


def test_deciding_while_labelling(owner, fake):
    link(owner, fake)
    p, ids, truth, lab = album(owner, fake, n=1)
    iid = ids["p0.png"]
    go(owner, p["id"], "suggest")
    a, b = owner.get(f"/items/{iid}/suggestions")
    put(owner, iid, [{"uid": "fromai01", "source": "ai", **a["ann"]}], finish=False)
    owner.post(f"/suggestions/{a['id']}", json={"state": "accepted"})
    owner.post(f"/suggestions/{b['id']}", json={"state": "rejected"})
    assert owner.get(f"/items/{iid}/suggestions") == [] and anns(owner, iid)[0]["source"] == "ai"
    owner.post(f"/suggestions/{b['id']}", json={"state": "open"})
    assert [s["id"] for s in owner.get(f"/items/{iid}/suggestions")] == [b["id"]]
    # Asked again, the model does not repeat what is labelled, and old suggestions are replaced.
    go(owner, p["id"], "suggest", items=[iid])
    left = owner.get(f"/items/{iid}/suggestions")
    assert [s["ann"]["label_id"] for s in left] == [lab["Owl"]] and left[0]["id"] != b["id"]


def test_finishing_a_file_drops_suggestions_nobody_used(owner, fake):
    link(owner, fake)
    p, ids, *_ = album(owner, fake, n=2)
    go(owner, p["id"], "suggest")
    owner.post(f"/items/{ids['p0.png']}/finish")
    assert owner.get(f"/items/{ids['p0.png']}/suggestions") == [] and len(owner.get(f"/items/{ids['p1.png']}/suggestions")) == 2
    assert owner.get(f"/projects/{p['id']}/ai")["counts"]["suggested"] == 1


def test_two_people_can_ask_about_different_files_at_once(owner, fake):
    link(owner, fake)
    p, ids, *_ = album(owner, fake, n=3)
    gate, think = threading.Event(), fake.think
    fake.think = lambda *a: (gate.wait(10), think(*a))[1]
    ask = lambda name, ok=True: owner.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest", "items": [ids[name]]}, ok=ok)  # noqa: E731
    a, b = ask("p0.png"), ask("p1.png")
    ask("p0.png", ok=409)
    gate.set()
    assert wait(owner, a["id"])["done"] == wait(owner, b["id"])["done"] == 1


def test_the_rules_are_given_to_the_model_and_private_things_are_not(owner, fake):
    link(owner, fake)
    ex = Image.Exif()
    ex[0x010E] = "HOME ADDRESS"
    raw, o = scene(0, (640, 480), exif=ex)
    fake.learn(raw, o)
    p = make(owner, name="Secret project", files={"private-name.png": raw})
    set_labels(owner, p, ("Cat",))
    owner.patch(f"/projects/{p['id']}/ai", json={"rules": "Label toys as well."})
    go(owner, p["id"], "suggest")
    asked = str(fake.seen[0][1])
    assert "Label toys as well." in asked and "- Cat" in asked
    for private in ("private-name", "Secret project", "Sara", "HOME ADDRESS"):
        assert private not in asked  # the stand-in also checks that the camera's notes are gone


# ---- checking
def test_checking_finds_each_kind_of_mistake(owner, fake):
    link(owner, fake)
    p, ids, truth, lab = album(owner, fake)
    t = lambda k: truth[f"p{k}.png"]  # noqa: E731
    put(owner, ids["p0.png"], [box("loosecat", lab["Cat"], t(0)[0], 0.3), box("goodowl1", lab["Owl"], t(0)[1])])
    put(owner, ids["p1.png"], [box("goodcat1", lab["Cat"], t(1)[0])])
    put(owner, ids["p2.png"], [box("wrongcat", lab["Owl"], t(2)[0]), box("goodowl2", lab["Owl"], t(2)[1])])
    put(owner, ids["p3.png"], [box("goodcat3", lab["Cat"], t(3)[0]), box("goodowl3", lab["Owl"], t(3)[1]), box("nothing1", lab["Cat"], {"x": 1900, "y": 700, "w": 300, "h": 200})])
    r = go(owner, p["id"], "review")
    assert r["done"] == 4
    page = owner.get(f"/projects/{p['id']}/ai")
    got = {(next(i["name"] for i in page["items"] if i["id"] == s["item_id"]), s["title"]): s for s in page["open"]}
    assert set(got) == {("p0.png", "Box is too loose"), ("p1.png", "Owl is missing"), ("p2.png", "Cat, not Owl"), ("p3.png", "Cat may not belong here")}
    assert all(s["reason"] for s in got.values())

    loose = got["p0.png", "Box is too loose"]
    owner.post(f"/suggestions/{loose['id']}/use")
    now = next(a for a in anns(owner, ids["p0.png"]) if a["uid"] == "loosecat")
    assert abs(now["data"]["w"] - t(0)[0]["w"]) < 2 and now["source"] == "ai"
    owner.post(f"/suggestions/{loose['id']}/use", ok=409)
    owner.post(f"/suggestions/{loose['id']}/undo")
    back = next(a for a in anns(owner, ids["p0.png"]) if a["uid"] == "loosecat")
    assert back["data"]["w"] == pytest.approx(t(0)[0]["w"] * 1.6, abs=0.1) and back["source"] == "person"

    for key, n in ((("p1.png", "Owl is missing"), 2), (("p2.png", "Cat, not Owl"), 2), (("p3.png", "Cat may not belong here"), 2)):
        iid, was = ids[key[0]], anns(owner, ids[key[0]])
        owner.post(f"/suggestions/{got[key]['id']}/use")
        assert len(anns(owner, iid)) == n
        assert all(a["label_id"] == lab[o["label"]] for a, o in zip(sorted(anns(owner, iid), key=lambda a: a["data"]["x"]), truth[key[0]]))
        owner.post(f"/suggestions/{got[key]['id']}/undo")
        assert sorted((a["uid"], a["label_id"], str(a["data"])) for a in anns(owner, iid)) == sorted((a["uid"], a["label_id"], str(a["data"])) for a in was)
    owner.post(f"/suggestions/{loose['id']}", json={"state": "rejected"})
    assert len(owner.get(f"/projects/{p['id']}/ai")["open"]) == 3
    # The files were checked, so another check has nothing new to do, unless asked to look again.
    assert owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "review"})["files"] == 0
    assert owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "review", "again": True})["files"] == 4


def test_a_label_changed_since_the_check_is_left_alone(owner, fake):
    link(owner, fake)
    p, ids, truth, lab = album(owner, fake, n=1)
    iid, (cat, owl) = ids["p0.png"], truth["p0.png"]
    put(owner, iid, [box("loosecat", lab["Cat"], cat, 0.3), box("goodowl1", lab["Owl"], owl)])
    go(owner, p["id"], "review")
    s = owner.get(f"/projects/{p['id']}/ai")["open"][0]
    put(owner, iid, [box("loosecat", lab["Cat"], cat, 0.1), box("goodowl1", lab["Owl"], owl)], finish=False)
    assert owner.get(f"/projects/{p['id']}/ai")["open"] == []
    owner.post(f"/suggestions/{s['id']}/use", ok=409)
    # Used, then changed by hand: taking it back would lose that work, so it is refused.
    go(owner, p["id"], "review", items=[iid])
    s = owner.get(f"/projects/{p['id']}/ai")["open"][0]
    owner.post(f"/suggestions/{s['id']}/use")
    put(owner, iid, [box("loosecat", lab["Cat"], cat, 0.2), box("goodowl1", lab["Owl"], owl)], finish=False)
    owner.post(f"/suggestions/{s['id']}/undo", ok=409)


def test_an_open_editor_notices_a_change_made_on_the_ai_page(owner, fake):
    link(owner, fake)
    p, ids, truth, lab = album(owner, fake, n=1)
    iid = ids["p0.png"]
    put(owner, iid, [box("loosecat", lab["Cat"], truth["p0.png"][0], 0.3)])
    rev = owner.get(f"/items/{iid}/work")["rev"]
    go(owner, p["id"], "review")
    owner.post(f"/suggestions/{owner.get(f'/projects/{p['id']}/ai')['open'][0]['id']}/use")
    owner.put(f"/items/{iid}/labels", json={"rev": rev, "anns": []}, ok=409)


# ---- comparing
def test_the_sample_shows_how_often_they_agree_without_showing_the_model_the_labels(owner, fake):
    link(owner, fake)
    p, ids, truth, lab = album(owner, fake)
    for k in range(4):
        cat, owl = truth[f"p{k}.png"]
        put(owner, ids[f"p{k}.png"], [box(f"thecat{k:02}", lab["Cat"], cat, 0.8 if k == 0 else 0.02), box(f"theowl{k:02}", lab["Owl"], owl, source="ai" if k == 3 else "person")])
    r = go(owner, p["id"], "sample")
    assert r["total"] == 3  # the file with a label from a model says nothing
    s = owner.get(f"/projects/{p['id']}/ai")["sample"]
    assert (s["files"], s["agreed"], s["same"], s["all"]) == (3, 2, 5, 7)
    assert all("The labels on this image" not in str(b) for _, b in fake.seen)
    assert owner.get(f"/projects/{p['id']}/ai")["open"] == [] and owner.get(f"/projects/{p['id']}/ai")["counts"]["suggested"] == 0


# ---- voice
def talk(api, f, kind="speech", labels=("Host", "Guest"), seconds=8.0, parts=None):
    f.hear(seconds, parts or [{"label": "Host", "a": 0.5, "b": 3.0, "text": "Hello there"}, {"label": "Guest", "a": 3.5, "b": 7.0, "text": "Good morning"}])
    p = make(api, "voice", {"a.wav": wav(seconds=seconds)}, voice_type=kind)
    set_labels(api, p, labels)
    p = api.get(f"/projects/{p['id']}")
    return p, api.get(f"/projects/{p['id']}/items")["items"][0]["id"], {x["name"]: x["id"] for x in p["labels"]}


@pytest.mark.parametrize("service", ("openai", "gemini"))
def test_models_that_listen(owner, fake, service):
    link(owner, fake, service)
    p, iid, lab = talk(owner, fake)
    assert owner.get(f"/projects/{p['id']}/ai")["sends"] == "recordings"
    go(owner, p["id"], "suggest")
    got = [s["ann"] for s in owner.get(f"/items/{iid}/suggestions")]
    assert got == [{"kind": "seg", "label_id": lab["Host"], "data": {"a": 0.5, "b": 3.0}, "text": "Hello there"}, {"kind": "seg", "label_id": lab["Guest"], "data": {"a": 3.5, "b": 7.0}, "text": "Good morning"}]
    put(owner, iid, [{"uid": "segment1", "kind": "seg", "label_id": lab["Guest"], "data": {"a": 0.5, "b": 3.0}, "text": "Hello there"}, {"uid": "segment2", "kind": "seg", "label_id": lab["Guest"], "data": {"a": 3.5, "b": 5.0, "ch": 0}, "text": "Good morning"}])
    go(owner, p["id"], "review")
    opened = owner.get(f"/projects/{p['id']}/ai")["open"]
    assert [s["title"] for s in opened] == ["Host, not Guest", "Too short"] and opened[1]["ann"]["data"] == {"a": 3.5, "b": 7.0, "ch": 0}


def test_long_recordings_go_in_pieces_and_times_stay_right(owner, fake, monkeypatch):
    from apm.ai import ask

    monkeypatch.setattr(ask, "PIECE", 5)
    link(owner, fake, "gemini")
    fake.hear(5.0, [{"label": "Host", "a": 1.0, "b": 2.0, "text": "part"}])
    p, iid, _ = talk(owner, fake, seconds=12.0)
    fake.hear(2.0, [{"label": "Guest", "a": 0.5, "b": 1.5, "text": "end"}])
    go(owner, p["id"], "suggest")
    assert [(s["ann"]["data"]["a"], s["ann"]["data"]["b"]) for s in owner.get(f"/items/{iid}/suggestions")] == [(1, 2), (6, 7), (10.5, 11.5)]


def test_claude_checks_transcripts_but_never_gets_the_recording(owner, fake):
    link(owner, fake)
    p, iid, lab = talk(owner, fake)
    page = owner.get(f"/projects/{p['id']}/ai")
    assert page["sends"] == "text" and page["cannot"]["review"] is None and "cannot listen" in page["cannot"]["suggest"] and "cannot listen" in page["cannot"]["sample"]
    owner.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest"}, ok=409)
    put(owner, iid, [{"uid": "segment1", "kind": "seg", "label_id": lab["Host"], "data": {"a": 0.5, "b": 3.0}, "text": "I like teh garden"}, {"uid": "segment2", "kind": "seg", "label_id": lab["Guest"], "data": {"a": 3.5, "b": 7.0}, "text": "So do I"}])
    go(owner, p["id"], "review")
    s = owner.get(f"/projects/{p['id']}/ai")["open"]
    assert [(x["title"], x["ann"]["text"]) for x in s] == [("The words may be wrong", "I like the garden")]
    owner.post(f"/suggestions/{s[0]['id']}/use")
    assert anns(owner, iid)[0]["text"] == "I like the garden"
    assert all(c["type"] == "text" for _, b in fake.seen for c in b["messages"][0]["content"])


def test_whole_clips(owner, fake):
    link(owner, fake, "gemini")
    p, iid, lab = talk(owner, fake, "clip", ("Happy", "Sad"), 2.0, [{"label": "Sad", "a": 0, "b": 2}])
    go(owner, p["id"], "suggest")
    assert owner.get(f"/items/{iid}/suggestions")[0]["ann"] == {"kind": "tag", "label_id": lab["Sad"], "data": {}, "text": None}
    put(owner, iid, [{"uid": "thelabel", "kind": "tag", "label_id": lab["Happy"], "data": {}}])
    go(owner, p["id"], "review")
    s = owner.get(f"/projects/{p['id']}/ai")["open"][0]
    assert s["title"] == "Sad, not Happy"
    owner.post(f"/suggestions/{s['id']}/use")
    assert [a["label_id"] for a in anns(owner, iid)] == [lab["Sad"]]


# ---- who may send what
def test_only_the_owner_sends_files_away_until_they_allow_more(team, fake):
    sara, lina = team["Sara"], team["Lina"]
    p, ids, *_ = album(sara, fake, n=2)
    link(sara, fake)
    link(lina, fake)
    lina.get(f"/projects/{p['id']}/ai", ok=404)
    sara.post(f"/projects/{p['id']}/bulk", json={"ids": [ids["p0.png"]], "assignee_id": lina.id})
    assert "Only the owner" in lina.get(f"/projects/{p['id']}/ai")["blocked"]
    lina.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest"}, ok=403)
    lina.patch(f"/projects/{p['id']}/ai", json={"who": "team"}, ok=403)
    assert fake.seen == []
    sara.patch(f"/projects/{p['id']}/ai", json={"who": "team"})
    assert go(lina, p["id"], "suggest")["total"] == 1  # only the file they were given
    assert go(lina, p["id"], "suggest", items=list(ids.values()))["total"] == 1
    lina.get(f"/items/{ids['p1.png']}/suggestions", ok=404)
    sara.patch(f"/projects/{p['id']}/ai", json={"who": "none"})
    sara.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest"}, ok=403)
    # A model on this computer sends nothing away, so everyone may use it.
    link(sara, fake, "local")
    lina.put("/ai/local", json={})
    assert lina.get(f"/projects/{p['id']}/ai")["blocked"] is None and go(lina, p["id"], "suggest", items=[ids["p0.png"]])["state"] == "done"


def test_an_address_on_another_computer_counts_as_sending():
    from apm.routers.ai import leaves

    assert not leaves("local", "http://127.0.0.1:11434") and not leaves("local", "http://localhost:1") and not leaves("local", "http://[::1]:1")
    assert leaves("local", "http://192.168.1.5:11434") and leaves("local", "http://localhost.example.com") and leaves("claude", "")


def test_a_second_labeller_never_sees_a_model_s_opinion(team, fake):
    sara, omar = team["Sara"], team["Omar"]
    link(sara, fake)
    p, ids, truth, lab = album(sara, fake, n=1)
    iid = ids["p0.png"]
    sara.post(f"/projects/{p['id']}/twice", json={"user_id": omar.id, "share": 1})
    go(sara, p["id"], "suggest")
    s = sara.get(f"/items/{iid}/suggestions")
    assert s and omar.get(f"/items/{iid}/suggestions") == [] and omar.get(f"/projects/{p['id']}/order", params={"status": "suggested"}) == []
    omar.post(f"/suggestions/{s[0]['id']}/use", ok=404)
    put(sara, iid, [box("loosecat", lab["Cat"], truth["p0.png"][0], 0.3)])
    go(sara, p["id"], "review")
    assert sara.get(f"/projects/{p['id']}/ai")["open"] and omar.get(f"/projects/{p['id']}/ai")["open"] == []


def test_an_annotator_who_uses_a_suggestion_sends_the_file_to_review_again(team, fake):
    sara, lina = team["Sara"], team["Lina"]
    link(sara, fake)
    p, ids, truth, lab = album(sara, fake, n=1)
    iid = ids["p0.png"]
    sara.post(f"/projects/{p['id']}/bulk", json={"ids": [iid], "assignee_id": lina.id})
    put(lina, iid, [box("loosecat", lab["Cat"], truth["p0.png"][0], 0.3), box("theowl01", lab["Owl"], truth["p0.png"][1])])
    go(sara, p["id"], "review")
    s = lina.get(f"/projects/{p['id']}/ai")["open"][0]
    lina.post(f"/suggestions/{s['id']}/use")
    assert lina.get(f"/items/{iid}")["status"] == "progress"


# ---- money and trouble
def test_the_estimate_is_shown_first_and_sends_nothing(owner, fake):
    p, ids, *_ = album(owner, fake)
    assert "Connect an AI service" in owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"}, ok=409).json()["detail"]
    link(owner, fake)
    a = owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"})
    assert a["files"] == 4 and a["leaves"] and a["sends"] == "images" and "30 days" in a["note"]
    # Four pictures cost at least their picture tokens, and at most those plus long answers.
    seen = sum(claude.tokens("claude-opus-5-6", w, h) for w, h in SIZES)
    assert seen * 4 / 1e6 < a["low"] < a["high"] < (seen + 4 * 1000) * 4 / 1e6 + 4 * 3000 * 20 / 1e6
    owner.put("/ai/claude", json={"model": "claude-sonnet-5-6"})
    assert owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"})["low"] == pytest.approx(a["low"] / 2)
    assert owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest", "limit": 2})["files"] == 2
    link(owner, fake, "local")
    b = owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"})
    assert (b["low"], b["high"], b["leaves"]) == (0, 0, False)
    assert fake.seen == []


def test_the_real_cost_is_counted(owner, fake):
    link(owner, fake)
    p, *_ = album(owner, fake)
    assert go(owner, p["id"], "suggest")["cost"] == pytest.approx(4 * (1000 * 4 + 100 * 20) / 1e6)


def test_prices():
    assert prices.of("claude", "claude-opus-5-6") == (4, 20) and prices.of("claude", "claude-haiku-4-5-20251001") == (1, 5) and prices.of("openai", "gpt-9") is None
    assert prices.of("claude", "claude-opus-5-60") is None and prices.of("local", "anything") == (0, 0)
    assert prices.of("gemini", "gemini-3.8-flash") == ((0.75, 3.75) if date.today() < date(2027, 1, 1) else (1.5, 7.5))


def test_sizes_the_services_will_not_shrink_again():
    assert claude.size("claude-opus-5-6", 640, 480) == (640, 480)
    for w, h in [*SIZES, (12000, 40), (40, 12000), (5000, 5000)]:
        for m, edge, most in (("claude-opus-5-6", 2576, 4784), ("claude-haiku-4-5", 1568, 1568)):
            a, b = claude.size(m, w, h)
            assert max(a, b) <= edge and claude.tokens(m, w, h) <= most and min(a, b) >= 1
            if min(a, b) > 20:
                assert a / b == pytest.approx(w / h, rel=0.03)
        a, b = others.OpenAI.size("x", w, h)
        assert max(a, b) <= 2048 and -(-a // 32) * -(-b // 32) <= 2500


def test_a_busy_service_is_tried_again(owner, fake):
    link(owner, fake, "openai")
    p, *_ = album(owner, fake, n=1)
    fake.fail = [(429, "slow down"), (503, "busy")]
    assert go(owner, p["id"], "suggest")["done"] == 1


@pytest.mark.parametrize("service", ("claude", "openai", "gemini"))
def test_no_credit_stops_the_run_with_the_reason(owner, fake, service):
    link(owner, fake, service)
    p, *_ = album(owner, fake)
    fake.fail = [(400, "Your credit balance is too low")] * 20
    r = go(owner, p["id"], "suggest")
    assert r["state"] == "failed" and "credit" in r["error"] and r["done"] == 0


@pytest.mark.parametrize("raw", ["not json", "[]", '{"objects": [{"label": "Cat"}]}', '{"objects": 5}', '{"objects": [{"label": "Cat", "box": {"x1": "a", "y1": 0, "x2": 1, "y2": 1}}]}'])
def test_an_answer_that_makes_no_sense_changes_nothing(owner, fake, raw):
    link(owner, fake)
    p, ids, *_ = album(owner, fake, n=1)
    fake.raw = raw
    r = go(owner, p["id"], "suggest")
    assert r["bad"] == 1 and r["done"] == 0 and "could not read" in r["why"] and owner.get(f"/items/{ids['p0.png']}/suggestions") == []


def test_places_outside_the_picture_and_unknown_labels_are_dropped(owner, fake):
    link(owner, fake)
    p, ids, _, lab = album(owner, fake, n=1)
    b = lambda x1, y1, x2, y2: {"x1": x1, "y1": y1, "x2": x2, "y2": y2}  # noqa: E731
    fake.raw = json.dumps({"objects": [{"label": "Cat", "box": b(-50, -50, 100, 100)}, {"label": "Cat", "box": b(-50, -50, 101, 100)}, {"label": "Dog", "box": b(1, 1, 50, 50)}, {"label": "Owl", "box": b(9000, 9000, 9100, 9100)}, {"label": "Owl", "box": b(300, 200, 200, 100)}]})
    go(owner, p["id"], "suggest")
    assert [(s["ann"]["label_id"], s["ann"]["data"]) for s in owner.get(f"/items/{ids['p0.png']}/suggestions")] == [(lab["Cat"], {"x": 0, "y": 0, "w": 100, "h": 100}), (lab["Owl"], {"x": 200, "y": 100, "w": 100, "h": 100})]


@pytest.mark.parametrize("reason,words", [("refusal", "chose not to answer"), ("max_tokens", "did not finish"), ("schema_enforcement_failed", "did not finish")])
def test_claude_stopping_early_is_not_read_as_an_answer(owner, fake, reason, words):
    link(owner, fake)
    p, *_ = album(owner, fake, n=1)
    fake.stop_reason = reason
    r = go(owner, p["id"], "suggest")
    assert r["bad"] == 1 and words in r["why"]


@pytest.mark.parametrize("service", ["openai", "gemini", "local"])
def test_the_other_services_stopping_early_too(owner, fake, service):
    link(owner, fake, service)
    p, *_ = album(owner, fake, n=1)
    fake.stop_reason = "max_tokens"
    r = go(owner, p["id"], "suggest")
    assert r["bad"] == 1 and "did not finish its answer" in r["why"]


def test_stopping_keeps_what_is_finished(owner, fake):
    link(owner, fake)
    p, *_ = album(owner, fake, n=12)
    gate, first = threading.Event(), threading.Semaphore(3)
    think = fake.think
    fake.think = lambda *a: (first.acquire(blocking=False) or gate.wait(10), think(*a))[1]
    r = owner.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest"})
    owner.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest"}, ok=409)
    while owner.get(f"/ai/runs/{r['id']}")["finished"] < 3:
        time.sleep(0.02)
    owner.post(f"/ai/runs/{r['id']}/stop")
    gate.set()
    r = wait(owner, r["id"])
    assert r["state"] == "stopped" and 3 <= r["done"] < 12
    assert owner.get(f"/projects/{p['id']}/ai")["counts"]["suggested"] == r["done"]
    assert owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"})["files"] == 12 - r["done"]


def test_a_run_cut_off_by_closing_the_app_is_marked(owner):
    p = make(owner)
    with dbm.SessionLocal() as db:
        db.add(AiRun(project_id=p["id"], mode="suggest", provider="claude", model="claude-opus-5-6", total=5))
        db.commit()
    worker.tidy()
    r = owner.get(f"/projects/{p['id']}/ai")["run"]
    assert r["state"] == "stopped" and "closed" in r["error"]


def test_deleting_the_project_in_the_middle_does_no_harm(owner, fake):
    link(owner, fake)
    p, *_ = album(owner, fake, n=8)
    fake.wait = 0.05
    r = owner.post(f"/projects/{p['id']}/ai/runs", json={"mode": "suggest"})
    owner.post(f"/projects/{p['id']}/delete", json={"name": p["name"]})
    for _ in range(200):
        if r["id"] not in worker._stop:
            break
        time.sleep(0.03)
    assert r["id"] not in worker._stop
    owner.get(f"/ai/runs/{r['id']}", ok=404)
    with dbm.SessionLocal() as db:
        assert db.query(Annotation).count() == 0 and db.query(Project).count() == 0


def test_a_project_needs_labels_first(owner, fake):
    link(owner, fake)
    p, *_ = album(owner, fake, names=(), n=1)
    assert "label" in owner.post(f"/projects/{p['id']}/ai/plan", json={"mode": "suggest"}, ok=409).json()["detail"]
