"""Running on a server: backups, moving to another computer or database, server mode, and people working at the same moment."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from conftest import PW, Api, wav

from apm import backup, config

SERVER = Path(__file__).parents[1]
PG = os.environ.get("APM_TEST_PG")
WORDS = "مساء الخير، and “good evening” 🦉"


@pytest.fixture
def space():
    d = Path(tempfile.mkdtemp(prefix="apm-p8-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def busy(team):
    """A team with real work in it."""
    me = team["Sara"]
    pics, talk = me.post("/sample", json={"kind": "image"})["id"], me.post("/sample", json={"kind": "voice"})["id"]
    labels = {p: me.get(f"/projects/{p}")["labels"] for p in (pics, talk)}
    i, s = me.get(f"/projects/{pics}/items")["items"][0], me.get(f"/projects/{talk}/items")["items"][0]
    me.put(f"/items/{i['id']}/labels", json={"rev": 0, "anns": [{"uid": "a1234567", "kind": "box", "label_id": labels[pics][0]["id"], "data": {"x": 1.5, "y": 2, "w": 30, "h": 40}}]})
    me.put(f"/items/{s['id']}/labels", json={"rev": 0, "anns": [{"uid": "b1234567", "kind": "seg", "label_id": labels[talk][0]["id"], "data": {"a": 0.25, "b": 1.5}, "text": WORDS}]})
    me.post(f"/items/{i['id']}/comments", json={"text": "Look here", "x": 5, "y": 6})
    me.get(f"/items/{s['id']}/wave", ok=None)  # makes a cache file, which a backup does not need
    return me


def seen(me: Api) -> dict:
    """Everything a person can see, to compare before and after."""
    out = {"people": me.get("/people")}
    for p in me.get("/projects"):
        d = me.get(f"/projects/{p['id']}")
        out[p["id"]] = (d["name"], d["labels"], d["groups"], [(x["name"], x["status"], me.get(f"/items/{x['id']}/work")["anns"], me.get(f"/items/{x['id']}/work")["comments"]) for x in me.get(f"/projects/{p['id']}/items")["items"]])
    return out


LOOK = f"""
import json, sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); sys.path.insert(0, {str(SERVER)!r})
from fastapi.testclient import TestClient
from apm.main import app
from test_phase8 import seen
class Me:
    def __init__(s, c): s.c = c
    def get(s, u): r = s.c.get("/api" + u); assert r.status_code == 200, (u, r.text); return r.json()
with TestClient(app, headers={{"x-apm": "1"}}, base_url="http://127.0.0.1") as c:
    assert c.post("/api/auth/signin", json={{"name": "Sara", "password": {PW!r}}}).status_code == 200
    p = c.post("/api/projects", json={{"name": "New here", "kind": "image", "labels": []}}); assert p.status_code < 300, p.text
    assert c.post(f"/api/projects/{{p.json()['id']}}/delete", json={{"name": "New here"}}).status_code < 300
    i = next(x for x in c.get("/api/projects").json()); f = c.get(f"/api/projects/{{i['id']}}/items").json()["items"][0]
    assert c.get(f"/api/items/{{f['id']}}/file").status_code == 200
    print("SEEN" + json.dumps(seen(Me(c))))
"""


def other(space: Path, name: str, db: str | None = None) -> dict:
    env = os.environ | {"APM_DATA": str(space / name), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    env.pop("APM_DATABASE_URL", None)
    env.pop("APM_TEST_PG", None)
    return env | ({"APM_DATABASE_URL": db} if db else {})


def run(env, *args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=SERVER, env=env, capture_output=True, text=True, encoding="utf-8", timeout=90)


def move_and_compare(busy, space, env):
    z = backup.save(space / "b")
    r = run(env, "-m", "apm.backup", "restore", str(z))
    assert r.returncode == 0 and "4 people, 2 projects, 2 labels" in r.stdout, r.stdout + r.stderr
    r = run(env, "-c", LOOK)
    assert r.returncode == 0, r.stderr[-3000:]
    got = json.loads(next(x for x in r.stdout.splitlines() if x.startswith("SEEN"))[4:])
    assert got == json.loads(json.dumps(seen(busy)))
    assert WORDS in json.dumps(got, ensure_ascii=False)


def test_a_backup_brings_everything_back_somewhere_else(busy, space):
    move_and_compare(busy, space, other(space, "new"))


@pytest.mark.skipif(not PG, reason="needs APM_TEST_PG")
def test_moving_between_sqlite_and_postgres(busy, space):
    """The tests run on PostgreSQL here: go to SQLite, and from there back to an empty PostgreSQL."""
    from sqlalchemy import create_engine, text

    move_and_compare(busy, space, home := other(space, "home"))
    r = run(home, "-m", "apm.backup", "save", str(space / "from-home"))
    assert r.returncode == 0, r.stderr
    name = f"apm_move_{os.getpid()}"
    eng = create_engine(PG + "/postgres", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    try:
        env = other(space, "server", f"{PG}/{name}")
        r = run(env, "-m", "apm.backup", "restore", str(next((space / "from-home").glob("*.zip"))))
        assert r.returncode == 0, r.stderr
        r = run(env, "-c", LOOK)  # it also makes a new project, which needs a free number
        assert r.returncode == 0, r.stderr[-3000:]
        assert json.loads(next(x for x in r.stdout.splitlines() if x.startswith("SEEN"))[4:]) == json.loads(json.dumps(seen(busy)))
    finally:
        with eng.connect() as c:
            c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        eng.dispose()


def test_a_backup_never_overwrites(busy, space):
    z = backup.save(space / "b")
    with pytest.raises(backup.Problem, match="already has accounts"):
        backup.restore(z)
    (space / "mine" / "files").mkdir(parents=True)
    (space / "mine" / "files" / "holiday.jpg").write_bytes(b"x")
    with pytest.raises(backup.Problem, match="already holds something else"):
        backup.save(space / "mine")
    assert (space / "mine" / "files" / "holiday.jpg").exists()
    for bad in (config.PROJECTS_DIR, config.PROJECTS_DIR / "1"):
        with pytest.raises(backup.Problem, match="outside the app"):
            backup.save(bad)


def test_a_second_backup_copies_only_what_is_new_and_old_ones_go(busy, space, monkeypatch):
    copied = []
    real = backup._copy
    monkeypatch.setattr(backup, "_copy", lambda a, b: (copied.append(b.name), real(a, b)))
    first = backup.save(space, keep=2)
    n = len(copied)
    assert n > 10 and not list((space / "files").rglob("cache"))
    time.sleep(1.1)
    second = backup.save(space, keep=2)
    assert len(copied) == n and first.exists()
    p = busy.get("/projects")[0]
    pid = p["id"]
    busy.post(f"/projects/{pid}/delete", json={"name": p["name"]})
    time.sleep(1.1)
    third = backup.save(space, keep=2)
    assert not first.exists() and (space / "files" / str(pid)).exists() and backup.check(second)  # the second still needs the files
    time.sleep(1.1)
    backup.save(space, keep=2)
    assert not second.exists() and third.exists() and not [f for f in (space / "files" / str(pid)).rglob("*") if f.is_file()]


def test_a_backup_from_before_the_new_name_still_opens(busy, space):
    """Until 28 December 2026 the app was called Annotation Pro Max."""
    z = backup.save(space)
    d = backup.about(z)
    (space / "files/.earmark-annotate").rename(space / "files/.annotation-pro-max")
    old = space / "backup-2026-12-27-120000.zip"
    with zipfile.ZipFile(z) as a, zipfile.ZipFile(old, "w") as b:
        for n in a.namelist():
            b.writestr(n, json.dumps(d | {"what": "Annotation Pro Max backup"}) if n == "about.json" else a.read(n))
    z.unlink()
    r = run(other(space, "new"), "-m", "apm.backup", "restore", str(old))
    assert r.returncode == 0, r.stderr
    backup.save(space)  # the same folder can be used again, and its files stay
    assert backup.check(old)


def test_a_damaged_backup_is_noticed(busy, space):
    z = backup.save(space)
    f = next(x for x in (space / "files").rglob("*.jpg"))
    whole = f.read_bytes()
    f.write_bytes(whole[:-5])
    with pytest.raises(backup.Problem, match="1 files are missing"):
        backup.check(z)
    f.write_bytes(whole[:-5] + b"12345")  # the right size, but not the right content
    r = run(other(space, "new"), "-m", "apm.backup", "restore", str(z))
    assert r.returncode == 1 and "differ from the originals: garden 0" in r.stderr
    d = backup.about(z)
    evil = space / "evil.zip"
    (space / "out.txt").write_text("x")
    with zipfile.ZipFile(evil, "w") as e:
        e.writestr("about.json", json.dumps(d | {"files": {"../out.txt": 1}, "counts": {}}))
    r = run(other(space, "new2"), "-m", "apm.backup", "restore", str(evil))
    assert r.returncode == 1 and "outside its folder" in r.stderr
    (space / "no.zip").write_bytes(b"hello")
    assert backup.main(["check", str(space / "no.zip")]) == 1


def test_a_backup_from_a_newer_app_is_refused(busy, space):
    z = backup.save(space)
    d = backup.about(z)
    with zipfile.ZipFile(z) as a, zipfile.ZipFile(space / "newer.zip", "w") as b:
        for n in a.namelist():
            data = a.read(n)
            if n == "settings.jsonl":
                data = b'{"key": "k", "value": "v", "mood": 1}\n'
                d["counts"]["settings"] = 1
            if n != "about.json":
                b.writestr(n, data)
        b.writestr("about.json", json.dumps(d))
    env = other(space, "new")
    r = run(env, "-m", "apm.backup", "restore", str(space / "newer.zip"))
    assert r.returncode == 1 and "newer version" in r.stderr
    r = run(env, "-m", "apm.backup", "restore", str(z))  # nothing was left half done
    assert r.returncode == 0, r.stderr


def test_a_backup_during_work_is_one_moment_in_time(busy, space):
    """Every save writes the same number into two labels. A backup must never hold two different numbers."""
    pid = next(p["id"] for p in busy.get("/projects") if p["kind"] == "image")
    lab, iid = busy.get(f"/projects/{pid}")["labels"][0]["id"], busy.get(f"/projects/{pid}/items")["items"][1]["id"]
    stop = []

    def work():
        rev, n = 0, 0
        while not stop:
            n += 1
            box = lambda u: {"uid": u, "kind": "box", "label_id": lab, "data": {"x": n % 500, "y": 1, "w": 20, "h": 20}}  # noqa: E731, B023
            rev = busy.put(f"/items/{iid}/labels", json={"rev": rev, "anns": [box("c1234567"), box("d1234567")]})["rev"]
        return n

    with ThreadPoolExecutor(1) as ex:
        job = ex.submit(work)
        time.sleep(0.3)
        for k in range(3):
            z = backup.save(space / str(k))
            with zipfile.ZipFile(z) as f:
                rows = [json.loads(x) for x in f.read("annotations.jsonl").splitlines()]
                rev = next(r["rev"] for r in map(json.loads, f.read("items.jsonl").splitlines()) if r["id"] == iid)
            x = [r["data"]["x"] for r in rows if r["item_id"] == iid]
            assert len(x) == 2 and x[0] == x[1] == rev % 500
        stop.append(1)
        assert job.result() > 5


# ---- people working at the same moment
def test_only_one_of_many_saves_at_once_wins(busy):
    pid = next(p["id"] for p in busy.get("/projects") if p["kind"] == "image")
    lab, iid = busy.get(f"/projects/{pid}")["labels"][0]["id"], busy.get(f"/projects/{pid}/items")["items"][2]["id"]
    people = [Api() for _ in range(8)]
    for a in people:
        a.post("/auth/signin", json={"name": "Sara", "password": PW})
    for rev in range(3):
        send = lambda k: people[k].put(f"/items/{iid}/labels", ok=None, json={"rev": rev, "anns": [{"uid": f"p{k}234567", "kind": "box", "label_id": lab, "data": {"x": k, "y": 1, "w": 9, "h": 9}}]}).status_code  # noqa: E731, B023
        with ThreadPoolExecutor(8) as ex:
            got = list(ex.map(send, range(8)))
        assert sorted(got) == [200] + [409] * 7
        w = busy.get(f"/items/{iid}/work")
        assert w["rev"] == rev + 1 and [a["data"]["x"] for a in w["anns"]] == [got.index(200)]


def test_the_same_folder_from_many_people_makes_one_group(owner):
    pid = owner.post("/projects", json={"name": "Talks", "kind": "voice", "voice_type": "speech", "labels": []})["id"]
    owner.patch(f"/projects/{pid}", json={"draft": False}, ok=None)
    people = [Api() for _ in range(6)]
    for a in people:
        a.post("/auth/signin", json={"name": "Sara", "password": PW})

    def send(k):
        return people[k].post(f"/projects/{pid}/files", files=[("files", (f"{k}.wav", wav(seconds=0.3 + k / 10), "audio/wav"))], data={"meta": json.dumps([{"path": f"Monday/{k}.wav"}])}, ok=None).status_code

    with ThreadPoolExecutor(6) as ex:
        assert all(s < 300 for s in ex.map(send, range(6)))
    names = [g["name"] for g in owner.get(f"/projects/{pid}")["groups"]]
    assert names.count("Monday") == 1 and owner.get(f"/projects/{pid}/items")["total"] == 6


# ---- server mode
@pytest.fixture
def site(space):
    """The app as it runs on a server, with nothing set up yet."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = other(space, "site") | {"APM_LOCAL": "0", "APM_PORT": str(port), "APM_ALLOWED_HOSTS": "labels.test,127.0.0.1", "APM_SETUP_CODE": "ab12cd34ef", "APM_SECRET_FILE": str(space / "key" / "secret.key")}
    (space / "key").mkdir()
    p = subprocess.Popen([sys.executable, "-m", "apm"], cwd=SERVER, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            httpx.get(url + "/api/health")
            break
        except httpx.TransportError:
            time.sleep(0.25)
    yield lambda ip="9.9.9.9": httpx.Client(base_url=url + "/api", headers={"x-apm": "1", "host": "labels.test", "x-forwarded-for": ip, "x-forwarded-proto": "https"}, timeout=20)
    p.kill()
    p.wait()


def test_server_mode(site):
    with site() as c:
        assert c.get("/auth/state").json() | {"smart": 0} == {"setup": True, "needs_code": True, "local": False, "idle_minutes": 10, "me": None, "people": [], "smart": 0}
        assert c.post("/auth/setup", json={"name": "Eve", "password": PW}).status_code == 403
        assert c.post("/auth/setup", json={"name": "Eve", "password": PW, "code": "zz"}).status_code == 403
        r = c.post("/auth/setup", json={"name": "Sara", "password": PW, "code": "AB12-CD34-EF"})
        assert r.status_code == 200
        k = r.headers["set-cookie"].lower()
        assert "secure" in k and "httponly" in k and "samesite=strict" in k
        assert c.get("/auth/state", headers={"host": "evil.test"}).status_code == 400
    with site() as c:
        s = c.get("/auth/state").json()
        assert s["people"] == [] and not s["setup"]  # strangers do not learn who works here
        for name in ("Sara", "Nobody"):
            r = c.post("/auth/signin", json={"name": name, "password": "wrong"})
            assert r.status_code == 401 and r.json()["detail"] == "That name or password is not right."
        for _ in range(5):
            r = c.post("/auth/signin", json={"name": "Sara", "password": "wrong"})
        assert r.status_code == 429
        assert c.post("/auth/signin", json={"name": "Sara", "password": PW}).status_code == 429
    with site("8.8.8.8") as c:  # someone guessing elsewhere does not lock the real person out
        assert c.post("/auth/signin", json={"name": "Sara", "password": PW}).status_code == 200


def test_every_name_in_the_code_exists():
    """A message that is only shown when something goes wrong must not break because of a slip in its text."""
    import ast
    import builtins

    for f in (SERVER / "apm").rglob("*.py"):
        tree, known, used = ast.parse(f.read_text("utf-8")), set(dir(builtins)) | {"__file__"}, set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import | ast.ImportFrom):
                known |= {(a.asname or a.name).split(".")[0] for a in n.names}
            elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                known.add(n.name)
            elif isinstance(n, ast.arg):
                known.add(n.arg)
            elif isinstance(n, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and n.name:
                known.add(n.name)
            elif isinstance(n, ast.Name):
                (used if isinstance(n.ctx, ast.Load) else known).add(n.id)
        assert not used - known, f"{f.name}: {used - known}"


def test_the_server_files_fit_together():
    """The names used in deploy/ must exist in the app."""
    root = SERVER.parent / "deploy"
    if not root.exists():
        pytest.skip("only in the project folder")
    known = (SERVER / "apm" / "config.py").read_text("utf-8")
    import re

    for f in ("Dockerfile", "compose.yaml", "setup.sh"):
        t = (root / f).read_bytes()
        assert b"\r" not in t, f"{f} would not work on Linux"
        for name in set(re.findall(r"\bAPM_[A-Z_]+", t.decode())) - {"APM_WEB_OUT"}:
            assert f'"{name}"' in known, name
