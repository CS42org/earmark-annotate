"""Bringing labels in, checking them, dividing files into training parts, and exporting."""
import contextlib
import re
import time
import uuid
import zipfile
from collections import defaultdict
from typing import Literal

import av
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from starlette.background import BackgroundTask

from .. import config, formats, measure, media, shapes, sound
from ..deps import Checker, Db, Owner, get_project
from ..guard import Route
from ..models import Annotation, Item, Label, Project, User
from .projects import log

router = APIRouter(route_class=Route)


def all_items(db, pid: int, only_done: bool = False) -> list[Item]:
    from ..models import Group

    q = select(Item).outerjoin(Group, Group.id == Item.group_id).where(Item.project_id == pid).order_by(Group.position, Item.name, Item.id)
    return list(db.scalars(q.where(Item.status == "done") if only_done else q))


def all_anns(db, pid: int) -> dict[int, list[Annotation]]:
    out = defaultdict(list)
    for a in db.scalars(select(Annotation).join(Item).where(Item.project_id == pid, Annotation.turn == 1).order_by(Annotation.id)):
        out[a.item_id].append(a)
    return out


@router.post("/projects/{pid}/import-labels")
def import_labels(pid: int, me: Owner, db: Db):
    """Reads the label files that arrived with the last upload."""
    p = get_project(db, me, pid)
    box = media.project_dir(pid, "incoming")
    waiting = [(f, f.with_suffix(".name")) for f in sorted(box.glob("*.data"))]
    files = [(n.read_text("utf-8") if n.exists() else f.name, f.read_bytes()) for f, n in waiting]
    items = all_items(db, pid)
    by_name, by_stem = {}, defaultdict(list)
    for i in items:
        by_name.setdefault(i.name.lower(), i)
        by_stem[formats.stem(i.name)].append(i)
        by_stem[re.sub(r"\s+", "_", formats.stem(i.name))].append(i)
    single = {s: v[0] for s, v in by_stem.items()}
    try:
        return bring_in(db, me, p, files, by_name, by_stem, single)
    finally:  # a strange file must not come back with every later import
        for f, n in waiting:
            f.unlink(missing_ok=True)
            n.unlink(missing_ok=True)


def bring_in(db, me: User, p, files: list, by_name: dict, by_stem: dict, single: dict) -> dict:
    pid, twins, full = p.id, set(), set()
    found = formats.read_all(files, p, single)
    labels = {x.name.lower(): x for x in p.labels}
    have = all_anns(db, pid)
    seen = {i: {(a.kind, a.label_id, repr(sorted(a.data.items())), a.text) for a in v} for i, v in have.items()}
    added, repeated, bad, no_file, new_labels, touched = 0, 0, 0, set(), [], {}
    for r in found.labels:
        base = r.file.replace("\\", "/").rsplit("/", 1)[-1]
        item = by_name.get(base.lower()) or single.get(formats.stem(base)) or single.get(base.lower())
        if not item:
            no_file.add(base)
            continue
        if len({x.id for x in by_stem[formats.stem(item.name)] if x.name.lower() == item.name.lower()}) > 1:
            twins.add(item.name)
        try:
            data = shapes.clean(r.kind, r.data, item.width, item.height, item.duration)
        except formats.BAD:
            bad += 1
            continue
        lab = None
        if r.label and r.label.strip():
            name = r.label.strip()[:80]
            lab = labels.get(name.lower())
            if not lab:
                lab = Label(project_id=pid, name=name, color=(found.colors.get(name) or formats.color_for(len(labels))).upper(), position=len(labels))
                db.add(lab)
                db.flush()
                labels[name.lower()] = lab
                new_labels.append(name)
        key = (r.kind, lab.id if lab else None, repr(sorted(data.items())), (r.text or "").strip() or None)
        if key in seen.setdefault(item.id, set()):
            repeated += 1
            continue
        if len(seen[item.id]) >= formats.MOST_LABELS:
            full.add(item.name)
            continue
        seen[item.id].add(key)
        db.add(Annotation(uid=formats.new_uid(), item_id=item.id, turn=1, kind=r.kind, label_id=key[1], data=data, text=key[3], source="import", created_by=me.id))
        touched[item.id] = item
        added += 1
    sk = found.skeleton
    if p.kind == "image" and not p.skeleton and isinstance(sk, dict) and isinstance(sk.get("points"), list) and 0 < len(sk["points"]) <= 200:
        n = len(sk["points"])
        p.skeleton = {"points": [str(x)[:40] for x in sk["points"]], "edges": [[a, b] for a, b in sk.get("edges", []) if isinstance(a, int) and isinstance(b, int) and 0 <= a < n and 0 <= b < n]}
    for item in touched.values():
        item.rev += 1
        if item.status == "todo":
            item.status = "progress"
            log(db, item, me, "started")
    db.commit()
    problems = [f"{x}: more than one file has this name, so its labels went to the first." for x in sorted(twins)]
    problems += [f"{x}: a file can hold {formats.MOST_LABELS:,} labels, so the rest were left out." for x in sorted(full)]
    problems += found.problems + [f"{x}: no file in this project has this name." for x in sorted(no_file)]
    return {"files": len(files), "added": added, "repeated": repeated, "unusable": bad, "on": len(touched), "new_labels": new_labels, "problems": problems[:100]}


class Parts(BaseModel):
    train: int = Field(70, ge=0, le=100)
    val: int = Field(20, ge=0, le=100)
    test: int = Field(10, ge=0, le=100)


def split_counts(db, pid: int) -> dict:
    d = {"train": 0, "val": 0, "test": 0, "none": 0}
    for s, n in db.execute(select(Item.split, func.count()).where(Item.project_id == pid).group_by(Item.split)):
        d[s or "none"] = n
    return d


@router.get("/projects/{pid}/split")
def get_split(pid: int, me: Checker, db: Db):
    p = get_project(db, me, pid)
    return split_counts(db, pid) | {"keep_groups": p.keep_groups}


@router.post("/projects/{pid}/split")
def split(pid: int, body: Parts, me: Owner, db: Db):
    p = get_project(db, me, pid)
    want = {k: v for k, v in body.model_dump().items() if v}
    if sum(want.values()) != 100 or "train" not in want:
        raise HTTPException(422, "The three parts must add up to 100, and training cannot be empty.")
    items = all_items(db, pid)
    if p.keep_groups:
        g = defaultdict(list)
        for i in items:
            g[i.group_id].append(i)
        blocks = sorted(g.values(), key=len, reverse=True)
    else:
        blocks = [[i] for i in sorted(items, key=lambda i: i.sha)]  # a fixed shuffle: the same files give the same parts
    got = dict.fromkeys(want, 0)
    for b in blocks:
        k = max(want, key=lambda k: (want[k] / 100 * len(items) - got[k], want[k]))
        got[k] += len(b)
        for i in b:
            i.split = k
    db.commit()
    return split_counts(db, pid) | {"keep_groups": p.keep_groups}


@router.get("/projects/{pid}/checks")
def checks(pid: int, me: Checker, db: Db):
    """Things worth fixing before an export."""
    p = get_project(db, me, pid)
    items, anns = all_items(db, pid), all_anns(db, pid)
    found: dict[str, list] = defaultdict(list)
    for i in items:
        mine = anns.get(i.id, [])
        if not mine:
            found["empty"].append(i)
        if any(a.label_id is None and a.kind not in ("tag", "flag") for a in mine):
            found["nolabel"].append(i)
        if p.kind == "image":
            small = [a for a in mine if a.kind in ("box", "poly", "mask") and (min(shapes.bounds(a.kind, a.data)[2:]) < 4)]
            twice = any(a.kind == b.kind == "box" and a.label_id == b.label_id and shapes.iou(("box", a.data), ("box", b.data), i.width, i.height) > 0.9 for k, a in enumerate(mine) for b in mine[k + 1 :])
        else:
            small = [a for a in mine if a.kind == "seg" and a.data["b"] - a.data["a"] < 0.05]
            s = sorted((a for a in mine if a.kind == "seg"), key=lambda a: a.data["a"])
            twice = any(b.data["a"] < a.data["b"] - 0.02 and a.label_id == b.label_id and a.data.get("ch") == b.data.get("ch") for a, b in zip(s, s[1:]))
        if small:
            found["small"].append(i)
        if twice:
            found["overlap"].append(i)
        if i.status == "review":
            found["review"].append(i)
        elif i.status != "done" and mine:
            found["unfinished"].append(i)
    kinds: dict[str, int] = defaultdict(int)
    for v in anns.values():
        for a in v:
            kinds[f"{a.kind}:{'' if a.label_id is None else 'y'}"] += 1
    fmts = formats.IMAGE_FORMATS if p.kind == "image" else formats.VOICE_FORMATS
    out = {f: sum(n for k, n in kinds.items() if formats.left_out(f, p, k.split(":")[0], 1 if k.endswith("y") else None)) for f in fmts}
    return {"files": len(items), "done": sum(i.status == "done" for i in items), "labels": sum(kinds.values()), "left_out": out,
            "found": [{"what": k, "files": len(v), "items": [{"id": i.id, "name": i.name} for i in v[:20]]} for k, v in found.items()]}


ABOUT = """Exported from Earmark Annotate.
Project: {name}
Format: {fmt}
Files: {files}
Labels: {labels}
{left}"""


def add_measurements(p: Project, rows: list[formats.Row]) -> None:
    lo, hi = p.pitch or (measure.LOW, measure.HIGH)
    for r in rows:
        parts = [a for a in r.anns if a.kind == "seg"]
        if not parts:
            continue
        try:
            s = sound.Loose(r.extra["path"]) if "path" in r.extra else sound.Sound(r.item)
        except (OSError, ValueError, IndexError, av.FFmpegError, media.Skip):
            continue  # the labels are still worth having
        r.extra["measured"] = {a.uid: measure.measure(s, a.data["a"], a.data["b"], a.data.get("ch"), lo, hi) for a in parts}


def build_zip(p: Project, rows: list[formats.Row], fmt: str, files: bool, split: bool, dest, tick=None) -> int:
    labels = sum(len(r.anns) for r in rows)
    missing: list[str] = []
    lost = sum(formats.left_out(fmt, p, a.kind, a.label_id) for r in rows for a in r.anns)
    if p.voice_type == "health" and fmt in ("csv", "json"):
        add_measurements(p, rows)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for path, raw in formats.write(fmt, p, rows, split):
            z.writestr(path, raw)
        if files:
            for r in rows:
                part = (r.item.split or "train") if split else "train"
                folder = f"images/{part}/" if fmt.startswith("yolo") else ("images/" if p.kind == "image" else "audio/") + (f"{part}/" if split and fmt == "coco" else "")
                if split and fmt in ("voc", "masks") or split and p.kind == "voice":
                    folder = f"{part}/{'JPEGImages' if fmt == 'voc' else 'images' if p.kind == 'image' else 'audio'}/"
                src = r.extra.get("path") or media.file_path(r.item)
                if not src.exists():
                    missing.append(r.name)
                    continue
                turned = None if "path" in r.extra else media.upright(r.item)
                if turned:
                    z.writestr(folder + r.name, turned, zipfile.ZIP_STORED)
                else:
                    z.write(src, folder + r.name, zipfile.ZIP_STORED)
        z.writestr("about.txt", ABOUT.format(name=p.name, fmt=fmt, files=len(rows), labels=labels - lost, left=f"Left out, because this format cannot hold them: {lost}\n" if lost else "") + "".join(f"Missing from the data folder, so not in this ZIP: {x}\n" for x in missing))
    return labels - lost


@router.get("/projects/{pid}/export")
def export(pid: int, me: Checker, db: Db, format: str, only: Literal["all", "done"] = "done", files: bool = False, split: bool = False, ready: bool = False):
    p = get_project(db, me, pid)
    if format not in (formats.IMAGE_FORMATS if p.kind == "image" else formats.VOICE_FORMATS):
        raise HTTPException(422, "Choose a format from the list.")
    if format == "masks" and len(p.labels) > 255:
        raise HTTPException(422, "PNG masks can hold up to 255 labels.")
    items = all_items(db, pid, only == "done")
    if not items:
        raise HTTPException(409, "No files are done yet. Finish some, or export every file." if only == "done" else "This project has no files yet.")
    rows = formats.rows_of(items, p.groups, all_anns(db, pid))
    dest = config.TMP_DIR / f"{uuid.uuid4().hex}.zip"
    try:
        build_zip(p, rows, format, files, split and any(i.split for i in items), dest)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return send_zip(dest, f"{p.name} {format}", ready)


def send_zip(dest, name: str, ready: bool = False):
    """Sends a finished ZIP. With `ready` it waits to be fetched, so the page can show a problem before the browser starts a download."""
    if ready:
        for old in config.TMP_DIR.glob("*.zip"):  # made earlier and never fetched
            with contextlib.suppress(FileNotFoundError):
                if old != dest and time.time() - old.stat().st_mtime > 3600:
                    media.drop(old)
        return {"url": f"/exports/{dest.stem}", "name": name}
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).strip()[:150] or "Project"
    return FileResponse(dest, media_type="application/zip", filename=f"{safe}.zip", background=BackgroundTask(dest.unlink, missing_ok=True))


@router.get("/exports/{key}")
def fetch(key: str, me: Checker, name: str = "Labels"):
    dest = config.TMP_DIR / f"{key}.zip"
    if not re.fullmatch(r"[0-9a-f]{32}", key) or not dest.exists():
        raise HTTPException(404, "This export is no longer here. Please export again.")
    return send_zip(dest, name)
