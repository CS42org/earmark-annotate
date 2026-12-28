"""Augmented copies: the preview, and frozen versions."""
import base64
import gzip
import io
import json
import logging
import os
import re
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf
from fastapi import APIRouter, HTTPException
from PIL import ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from .. import augment as aug
from .. import config, formats, media, sound
from ..db import SessionLocal as OpenSession
from ..guard import Route
from ..deps import Checker, Db, Owner, get_item, get_project
from ..models import Annotation, Item, Project, User, Version
from .share import all_anns, all_items, build_zip, send_zip

log = logging.getLogger("apm")
router = APIRouter(route_class=Route)
LONGEST = 40 * 60  # seconds; a longer recording is kept, but not copied
jobs = ThreadPoolExecutor(1, thread_name_prefix="versions")
stopping = threading.Event()


class Recipe(BaseModel, extra="forbid"):
    steps: dict[str, float]
    copies: int = Field(2, ge=1, le=10)
    seed: int = Field(1, ge=0, le=2**31)
    only: str = Field("done", pattern="^(done|all)$")


class Try(Recipe):
    item: int | None = None
    look: int = Field(0, ge=0)


def tidy() -> None:
    """A version that was being made when the app closed cannot be finished."""
    stopping.clear()
    with OpenSession() as db:
        db.execute(update(Version).where(Version.status == "making").values(status="failed", message="The app was closed before this version was finished."))
        db.commit()


def stop() -> None:
    stopping.set()


def steps_of(p: Project, r: Recipe) -> dict:
    try:
        return aug.clean_recipe(p.kind, r.steps)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def folder(v: Version) -> Path:
    return config.PROJECTS_DIR / str(v.project_id) / "versions" / str(v.id)


def rules(p) -> aug.Rules:
    swap, order, _ = aug.side_swaps(p.labels, p.skeleton)
    return aug.Rules(swap, order)


def picture(item: Item, anns: list) -> aug.Picture:
    return aug.Picture(media.flatten(ImageOps.exif_transpose(media.open_image(media.file_path(item)))), [aug.ann(a) for a in anns])


def tally(db, p: Project) -> dict:
    """Files in each part, for done files and for all of them."""
    out = {k: {"train": 0, "val": 0, "test": 0} for k in ("done", "all")}
    for s, st, n in db.execute(select(Item.split, Item.status, func.count()).where(Item.project_id == p.id).group_by(Item.split, Item.status)):
        out["all"][s or "train"] += n
        if st == "done":
            out["done"][s or "train"] += n
    out["divided"] = bool(db.scalar(select(Item.id).where(Item.project_id == p.id, Item.split.is_not(None)).limit(1)))
    return out


def version_out(v: Version, people: dict) -> dict:
    return {"id": v.id, "number": v.number, "status": v.status, "progress": v.progress, "message": v.message, "recipe": v.recipe, "counts": v.counts, "by": people.get(v.created_by), "at": v.created_at}


@router.get("/projects/{pid}/augment")
def overview(pid: int, me: Checker, db: Db):
    p = get_project(db, me, pid)
    people = {u.id: u.name for u in db.scalars(select(User))}
    vs = list(db.scalars(select(Version).where(Version.project_id == pid).order_by(Version.number.desc())))
    known = aug.IMAGE_STEPS if p.kind == "image" else aug.VOICE_STEPS
    return {"files": tally(db, p), "next": (vs[0].number if vs else 0) + 1, "versions": [version_out(v, people) for v in vs], "steps": {k: {"kind": v[0], "start": v[1], "least": v[2], "most": v[3]} for k, v in known.items()}}


@router.post("/projects/{pid}/augment/preview")
def preview(pid: int, body: Try, me: Checker, db: Db):
    p = get_project(db, me, pid)
    steps = steps_of(p, body)
    tags = list(db.scalars(select(Annotation.text).join(Item, Item.id == Annotation.item_id).where(Item.project_id == pid, Annotation.kind == "tag", Annotation.text.is_not(None)).distinct().limit(500)))
    above = 0
    if p.kind == "voice" and "phone" in steps:
        above = sum(d["lo"] > 3400 for d in db.scalars(select(Annotation.data).join(Item, Item.id == Annotation.item_id).where(Item.project_id == pid, Annotation.kind == "freq", Annotation.turn == 1)))
    out = {"advice": aug.advice(p.kind, p.voice_type, steps, p.labels, p.skeleton, tags, above), "item": None, "original": None, "copies": []}
    q = select(Item.id).where(Item.project_id == pid, func.coalesce(Item.split, "train") == "train")
    good = q.where(Item.id.in_(select(Annotation.item_id).where(Annotation.turn == 1, Annotation.kind != "tag")))
    ids = list(db.scalars(good.order_by(Item.id))) or list(db.scalars(q.order_by(Item.id)))
    if not ids:
        return out
    item = get_item(db, me, body.item) if body.item in ids else db.get(Item, ids[body.look % len(ids)])
    out["item"] = {"id": item.id, "name": item.name}
    mine = lambda i: list(db.scalars(select(Annotation).where(Annotation.item_id == i.id, Annotation.turn == 1)))  # noqa: E731
    try:
        if p.kind == "image":
            src = aug.shrink(picture(item, mine(item)), 760)
            out["original"] = show(src)
            r = rules(p)
            more = lambda rng: [aug.shrink(picture(i, mine(i)), 420) for i in (db.get(Item, ids[int(k)]) for k in rng.integers(0, len(ids), 3))]  # noqa: E731
            small = aug.shrink(src, 480)
            if steps:
                out["copies"] = [show(aug.image_copy(small, steps, aug.rng_for(body.seed, f"{item.sha}/{body.look}", i), r, more)) for i in range(4)]
        else:
            src = excerpt(item, mine(item))
            out["original"] = hear(src)
            if steps:
                out["copies"] = [hear(aug.voice_copy(src, steps, aug.rng_for(body.seed, f"{item.sha}/{body.look}", i))) for i in range(4)]
    except (media.Skip, OSError):
        raise HTTPException(422, f"“{item.name}” could not be read.") from None
    return out


def show(p: aug.Picture) -> dict:
    return aug.view(p) | {"src": "data:image/jpeg;base64," + base64.b64encode(aug.jpeg(p.im)).decode()}


def excerpt(item: Item, anns: list, most: float = 8) -> aug.Clip:
    """A few seconds around the first label, light enough to send to the screen."""
    s = sound.Sound(item)
    starts = [a.data.get("a", a.data.get("t")) for a in anns if a.kind != "tag"]
    a = max(0.0, min(min(starts, default=0) - 0.3, s.seconds - most)) if s.seconds > most else 0.0
    b = min(s.seconds, a + most)
    x, step = s.part(a, b), max(1, s.rate // 16000)
    if step > 1:
        x = aug.resample_poly(x, 1, step).astype(np.float32)
    moved = [aug.move_voice_label(aug.ann(q), 1, -a, 1, b - a, s.rate / step / 2) for q in anns if q.kind != "tag"]
    return aug.Clip(x[None], round(s.rate / step), [q for q in moved if q])


def hear(c: aug.Clip) -> dict:
    b = io.BytesIO()
    sf.write(b, c.x[0], c.rate, format="WAV", subtype="PCM_16")
    n = 160
    bars = [float(np.abs(k).max()) if len(k) else 0 for k in np.array_split(c.x[0], n)]
    top = max(max(bars), 1e-3)
    return {"seconds": c.seconds, "bars": [round(v / top, 3) for v in bars], "anns": [{"kind": a.kind, "label_id": a.label_id, "data": a.data} for a in c.anns], "src": base64.b64encode(b.getvalue()).decode()}


# ---------------------------------------------------------------- versions
@router.post("/projects/{pid}/versions", status_code=201)
def save(pid: int, body: Recipe, me: Owner, db: Db):
    p = get_project(db, me, pid)
    steps = steps_of(p, body)
    items = all_items(db, pid, body.only == "done")
    if not items:
        raise HTTPException(409, "No files are done yet. Finish some, or use every file." if body.only == "done" else "This project has no files yet.")
    if db.scalar(select(Version.id).where(Version.project_id == pid, Version.status == "making").limit(1)):
        raise HTTPException(409, "Another version is still being made.")
    train = [i for i in items if (i.split or "train") == "train"]
    if steps and not train:
        raise HTTPException(409, "There are no training files to copy.")
    copies = body.copies if steps else 0
    need = sum(i.size if p.kind == "image" else (i.duration or 0) * (i.rate or 16000) * 2 * min(2, i.channels or 1) for i in train) * copies * 1.3
    if need > shutil.disk_usage(config.DATA_DIR).free - 2 * 1024**3:
        raise HTTPException(507, f"The copies need about {need / 1024**3:.1f} GB, and there is not enough free space.")
    number = (db.scalar(select(func.max(Version.number)).where(Version.project_id == pid)) or 0) + 1
    v = Version(project_id=pid, number=number, recipe={"steps": steps, "copies": copies, "seed": body.seed, "only": body.only}, created_by=me.id,
                counts={"originals": len(train), "copies": len(train) * copies, "val": sum(i.split == "val" for i in items), "test": sum(i.split == "test" for i in items)})
    db.add(v)
    db.commit()
    jobs.submit(run, v.id)
    return version_out(v, {me.id: me.name})


def run(vid: int) -> None:
    try:
        with OpenSession() as db:
            make(db, db.get(Version, vid))
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, Stopped):
            log.exception("version %s", vid)
        with OpenSession() as db:
            v = db.get(Version, vid)
            if v:
                shutil.rmtree(folder(v), ignore_errors=True)
                v.status, v.message = "failed", str(e) if isinstance(e, (media.Skip, Stopped)) else "Something went wrong while making the copies. The app's log has the details."
                db.commit()


class Stopped(Exception):
    pass


def make(db, v: Version | None) -> None:
    if not v:
        return
    p, r = db.get(Project, v.project_id), v.recipe
    home = folder(v)
    (home / "files").mkdir(parents=True, exist_ok=True)
    rows = formats.rows_of(all_items(db, p.id, r["only"] == "done"), p.groups, all_anns(db, p.id))
    names = {x.name.rpartition(".")[0].lower() for x in rows}
    # plain copies of everything, so that nothing done in the library while this runs can change the version
    facts = lambda i: {k: getattr(i, k) for k in ("id", "project_id", "key", "display", "ext", "sha", "split", "status", "width", "height", "duration", "rate", "channels")}  # noqa: E731
    jobs_ = [(SimpleNamespace(**facts(x.item)), x.name, x.group, [aug.ann(a) for a in x.anns]) for x in rows]
    meta = {"kind": p.kind, "voice_type": p.voice_type, "name": p.name, "skeleton": p.skeleton, "pitch": p.pitch, "labels": [{"id": x.id, "name": x.name, "color": x.color} for x in p.labels]}
    rule, steps, train = rules(p), r["steps"], [j for j in jobs_ if (j[0].split or "train") == "train"]
    vid = v.id
    db.commit()
    out, done, lock, skipped = {}, [0], threading.Lock(), []

    def one(n: int) -> None:
        item, name, group, anns = jobs_[n]
        if stopping.is_set():
            raise Stopped("The app was closed before this version was finished.")
        got = [keep_original(home, item, name, group, anns)]
        if steps and (item.split or "train") == "train":
            for c in range(r["copies"]):
                made = copy_of(home, p_kind, item, name, group, anns, steps, r["seed"], c, rule, train, names)
                got += [made] if made else []
                if not made:
                    skipped.append(name)
                    break
        out[n] = got
        with lock:
            done[0] += 1

    p_kind = p.kind
    with ThreadPoolExecutor(max(2, min(8, (os.cpu_count() or 4) // 3))) as pool:
        tasks = [pool.submit(one, n) for n in range(len(jobs_))]
        for t in tasks:
            while True:
                try:
                    t.result(timeout=0.5)
                    break
                except TimeoutError:
                    pass
                finally:
                    fresh = db.execute(update(Version).where(Version.id == vid, Version.status == "making").values(progress=round(done[0] / len(jobs_), 3)))
                    db.commit()
                if not fresh.rowcount:  # deleted by the owner
                    for x in tasks:
                        x.cancel()
                    shutil.rmtree(home, ignore_errors=True)
                    return
    files = [f for n in range(len(jobs_)) for f in out[n]]
    (home / "labels.json.gz").write_bytes(gzip.compress(json.dumps({"project": meta, "files": files}, ensure_ascii=False).encode()))
    v = db.get(Version, vid)
    if not v:
        shutil.rmtree(home, ignore_errors=True)
        return
    made = sum(f["copy"] for f in files)
    v.counts = v.counts | {"copies": made, "labels": sum(len(f["anns"]) for f in files)}
    v.status, v.progress, v.message = "ready", 1, f"{len(set(skipped))} recordings are longer than 40 minutes, so they were kept but not copied." if skipped else None
    db.commit()


def entry(item, name: str, group: str, anns: list[aug.Ann], file: str, copy: bool, **new) -> dict:
    facts = {k: getattr(item, k) for k in ("split", "status", "width", "height", "duration", "rate")} | new
    return {"name": name, "group": group, "file": file, "copy": copy, "item": facts, "anns": [vars(a) for a in anns]}


def keep_original(home: Path, item, name: str, group: str, anns: list) -> dict:
    src, file = media.file_path(item), f"{item.key}"
    turned = media.upright(item) if item.width else None
    if turned:
        (home / "files" / file).write_bytes(turned)
    else:
        try:
            os.link(src, home / "files" / file)  # the same bytes under a second name: no extra space
        except OSError:
            shutil.copyfile(src, home / "files" / file)
    return entry(item, name, group, anns, file, False)


def copy_of(home: Path, kind: str, item, name: str, group: str, anns: list, steps: dict, seed: int, c: int, rule: aug.Rules, train: list, names: set) -> dict | None:
    rng = aug.rng_for(seed, item.sha, c)
    base, _, ext = name.rpartition(".")
    new = f"{base}_copy{c + 1}"
    if new.lower() in names:
        new += "_" + item.key[:6]
    if kind == "image":
        more = lambda g: [aug.shrink(picture(train[int(k)][0], train[int(k)][3]), max(item.width, item.height)) for k in g.integers(0, len(train), 3)]  # noqa: E731
        q = aug.image_copy(picture(item, anns), steps, rng, rule, more)
        ext = "png" if ext.lower() in ("png", "bmp", "tif", "tiff") else "jpg"
        file = f"{uuid.uuid4().hex}.{ext}"
        q.im.save(home / "files" / file, **({"compress_level": 4} if ext == "png" else {"quality": 93}))
        return entry(item, f"{new}.{ext}", group, q.anns, file, True, width=q.im.width, height=q.im.height, split="train" if item.split else None)
    if (item.duration or 0) > LONGEST:
        return None
    x, rate = media.decode_audio(media.file_path(item), mono=(item.channels or 1) != 2)
    q = aug.voice_copy(aug.Clip(x, rate, anns), steps, rng)
    file = f"{uuid.uuid4().hex}.wav"
    sf.write(home / "files" / file, q.x.T, rate, subtype="PCM_16")
    return entry(item, f"{new}.wav", group, q.anns, file, True, duration=round(q.seconds, 3), rate=rate)


def get_version(db, me, vid: int) -> Version:
    v = db.get(Version, vid)
    if not v:
        raise HTTPException(404, "This version does not exist.")
    get_project(db, me, v.project_id)
    return v


@router.get("/versions/{vid}")
def one_version(vid: int, me: Checker, db: Db):
    v = get_version(db, me, vid)
    return version_out(v, {u.id: u.name for u in db.scalars(select(User))})


@router.delete("/versions/{vid}")
def remove(vid: int, me: Owner, db: Db):
    v = get_version(db, me, vid)
    home = folder(v)
    db.delete(v)
    db.commit()
    shutil.rmtree(home, ignore_errors=True)
    return {"ok": True}


@router.get("/versions/{vid}/export")
def export(vid: int, me: Checker, db: Db, format: str, files: bool = True, ready: bool = False):
    v = get_version(db, me, vid)
    if v.status != "ready":
        raise HTTPException(409, "This version is not ready.")
    d = json.loads(gzip.decompress((folder(v) / "labels.json.gz").read_bytes()))
    if format not in (formats.IMAGE_FORMATS if d["project"]["kind"] == "image" else formats.VOICE_FORMATS):
        raise HTTPException(422, "Choose a format from the list.")
    p = SimpleNamespace(**d["project"] | {"labels": [SimpleNamespace(**x) for x in d["project"]["labels"]]})
    if format == "masks" and len(p.labels) > 255:
        raise HTTPException(422, "PNG masks can hold up to 255 labels.")
    rows = [formats.Row(SimpleNamespace(**f["item"]), f["name"], f["group"], [aug.Ann(**a) for a in f["anns"]], extra={"path": folder(v) / "files" / f["file"], "seconds": f["item"]["duration"]}) for f in d["files"]]
    dest = config.TMP_DIR / f"{uuid.uuid4().hex}.zip"
    try:
        build_zip(p, rows, format, files, any(r.item.split for r in rows), dest)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return send_zip(dest, f"{re.sub(r'\s+', ' ', p.name)} version {v.number} {format}", ready)
