import io
import os
import shutil
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(tempfile.mkdtemp(prefix="apm-test-"))
os.environ.update(APM_DATA=str(ROOT), APM_LOCAL="1", APM_ALLOWED_HOSTS="testserver,127.0.0.1,localhost")
os.environ.pop("APM_DATABASE_URL", None)
if pg := os.environ.get("APM_TEST_PG"):  # postgresql+psycopg://user@host:port  Each run makes its own empty database there, and drops it at the end.
    from sqlalchemy import create_engine, text

    PG, PG_NAME = create_engine(pg + "/postgres", isolation_level="AUTOCOMMIT"), f"apm_test_{os.getpid()}"
    with PG.connect() as _c:
        _c.execute(text(f"CREATE DATABASE {PG_NAME}"))
    os.environ["APM_DATABASE_URL"] = f"{pg}/{PG_NAME}"
sys.path.insert(0, str(Path(__file__).parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from apm import db as dbm, security  # noqa: E402
from apm.main import app  # noqa: E402
from apm.routers import auth  # noqa: E402

security._N = 2**10  # quick hashing in tests only
PW = "correct horse"


class Api:
    """A person's browser."""

    portal = None  # one event loop for all requests: a new one each time would use up the computer's network ports

    def __init__(self, **kw):
        self.c = TestClient(app, headers={"x-apm": "1"}, **kw)
        self.c.portal = Api.portal

    def __getattr__(self, verb):
        def call(url, *a, ok=True, **kw):
            r = getattr(self.c, verb)("/api" + url, *a, **kw)
            if ok is True:
                assert r.status_code < 400, f"{verb} {url}: {r.status_code} {r.text}"
                return r.json() if "json" in r.headers.get("content-type", "") else r
            if ok is not None:
                assert r.status_code == ok, f"{verb} {url}: {r.status_code} {r.text}"
            return r

        return call


@pytest.fixture(scope="session", autouse=True)
def _start():
    with TestClient(app) as c:
        Api.portal = c.portal
        yield
    dbm.engine.dispose()
    shutil.rmtree(ROOT, ignore_errors=True)
    if pg:
        with PG.connect() as c:
            c.execute(text(f"DROP DATABASE {PG_NAME} WITH (FORCE)"))
        PG.dispose()


@pytest.fixture(autouse=True)
def _clean():
    auth.throttle._d.clear()
    yield
    with dbm.engine.begin() as c:
        for t in reversed(dbm.Base.metadata.sorted_tables):
            c.execute(t.delete())


@pytest.fixture
def owner():
    a = Api()
    a.recovery = a.post("/auth/setup", json={"name": "Sara", "password": PW})["recovery_code"]
    return a


@pytest.fixture
def team(owner):
    out = {"Sara": owner}
    for n, r in (("Omar", "reviewer"), ("Lina", "annotator"), ("Yusuf", "annotator")):
        uid = owner.post("/people", json={"name": n, "role": r, "password": PW})["id"]
        a = Api()
        a.post("/auth/signin", json={"name": n, "password": PW})
        a.id = uid
        out[n] = a
    return out


def png(w=64, h=48, color=None, fmt="PNG", **kw) -> bytes:
    rng = np.random.default_rng()
    im = Image.new("RGB", (w, h), color) if color else Image.fromarray(rng.integers(0, 255, (h, w, 3), dtype=np.uint8))
    b = io.BytesIO()
    im.save(b, fmt, **kw)
    return b.getvalue()


def wav(x: np.ndarray | None = None, rate=16000, seconds=1.0, channels=1) -> bytes:
    if x is None:
        t = np.arange(int(rate * seconds)) / rate
        x = 0.4 * np.sin(2 * np.pi * (200 + np.random.default_rng().random() * 50) * t)
    if channels == 2 and x.ndim == 1:
        x = np.stack([x, x * 0.5])
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x.T if x.ndim == 2 else x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()


def send(api, pid, files: dict, mtimes: dict | None = None, ok=True):
    import json

    names = list(files)
    meta = [{"path": n, "mtime": (mtimes or {}).get(n)} for n in names]
    return api.post(f"/projects/{pid}/files", files=[("files", (n.rsplit("/", 1)[-1], files[n])) for n in names], data={"meta": json.dumps(meta)}, ok=ok)


def make(api, kind="image", files=None, name="Garden", mode="folder", **kw):
    p = api.post("/projects", json={"name": name, "kind": kind, **kw})
    send(api, p["id"], files if files is not None else {f"g/{'morning' if i < 3 else 'evening'}/{'m' if i < 3 else 'e'}_{i:03}.png": png() for i in range(6)})
    api.post(f"/projects/{p['id']}/regroup", json={"mode": mode})
    api.patch(f"/projects/{p['id']}", json={"draft": False})
    return api.get(f"/projects/{p['id']}")


def pytest_collection_modifyitems(items):
    """APM_PART=2/3 runs the second third, so that a long file can run in several processes at once."""
    if part := os.environ.get("APM_PART"):
        k, n = map(int, part.split("/"))
        items[:] = items[k - 1 :: n]
