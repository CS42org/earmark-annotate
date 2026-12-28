import json
import random
import re
import shutil
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select, update

from .. import config, media, sample
from ..deps import Db, Me, Owner, get_project, may_see
from ..guard import Route
from ..models import Annotation, Event, Group, Item, Label, Project, User, now

router = APIRouter(route_class=Route)
COLORS = ["#3B8EEA", "#8E4EC6", "#5BB318", "#F5A524", "#E54D9C", "#12A594", "#E5484D", "#7A8594"]
VOICE_TYPES = ("speech", "health", "clip", "sounds")
STATUSES = ("todo", "progress", "review", "done")


def counts(db, me: User, where) -> dict:
    rows = db.execute(select(Item.status, func.count()).where(where, may_see(me)).group_by(Item.status)).all()
    d = dict.fromkeys(STATUSES, 0) | {s: n for s, n in rows}
    return d | {"all": sum(d.values())}


def project_out(db, p: Project, me: User) -> dict:
    return {"id": p.id, "name": p.name, "kind": p.kind, "voice_type": p.voice_type, "draft": p.draft, "review": p.review,
            "keep_groups": p.keep_groups, "skeleton": p.skeleton, "pitch": p.pitch or [75, 600], "opened_at": p.opened_at, "counts": counts(db, me, Item.project_id == p.id)}


@router.get("/projects")
def list_projects(me: Me, db: Db):
    q = select(Project).where(Project.draft.is_(False)).order_by(Project.opened_at.desc())
    if me.role == "annotator":
        q = q.where(Project.id.in_(select(Item.project_id).where(may_see(me))))
    return [project_out(db, p, me) for p in db.scalars(q)]


class ProjectIn(BaseModel):
    name: str = Field("Untitled project", max_length=120)
    kind: str = Field(pattern="^(image|voice)$")
    voice_type: str | None = Field(None, pattern="^(speech|health|clip|sounds)$")


@router.post("/projects", status_code=201)
def create(body: ProjectIn, me: Owner, db: Db):
    p = Project(name=body.name.strip() or "Untitled project", kind=body.kind, draft=True, created_by=me.id,
                voice_type=(body.voice_type or "speech") if body.kind == "voice" else None)
    db.add(p)
    db.commit()
    for old in ("incoming", "cache"):  # numbers are used again, so nothing of a removed project may wait here
        media.drop_folder(config.PROJECTS_DIR / str(p.id) / old)
    return project_out(db, p, me)


class SampleIn(BaseModel):
    kind: Literal["image", "voice"]
    voice_type: str = Field("speech", pattern="^(speech|health)$")


@router.post("/sample", status_code=201)
def sample_project(body: SampleIn, me: Owner, db: Db):
    p = sample.make(db, me, body.kind, body.voice_type)
    db.commit()
    return {"id": p.id}


@router.get("/projects/{pid}")
def detail(pid: int, me: Me, db: Db):
    p = get_project(db, me, pid)
    p.opened_at = now()
    db.commit()
    per_group = {g: (n, s or 0, a, b) for g, n, s, a, b in db.execute(
        select(Item.group_id, func.count(), func.sum(case((Item.status.in_(("review", "done")), 1), else_=0)),
               func.count(Item.assignee_id), func.count(func.distinct(Item.assignee_id)))
        .where(Item.project_id == pid, may_see(me)).group_by(Item.group_id))}
    used = dict(db.execute(select(Annotation.label_id, func.count(func.distinct(Annotation.item_id))).join(Item, Item.id == Annotation.item_id)
                           .where(Item.project_id == pid, Annotation.turn == 1, may_see(me)).group_by(Annotation.label_id)).all())
    first = select(func.min(Item.id)).where(Item.project_id == pid, may_see(me)).group_by(Item.group_id)
    cover = {i.group_id: {"id": i.id, "v": i.key[:8]} for i in db.scalars(select(Item).where(Item.id.in_(first)))}
    groups = [{"id": g.id, "name": g.name, "cover": cover.get(g.id), "assignee_id": g.assignee_id, "count": per_group.get(g.id, (0,))[0],
               "labelled": per_group.get(g.id, (0, 0))[1], "own_files": per_group.get(g.id, (0, 0, 0, 0))[2] > 0}
              for g in p.groups if me.role != "annotator" or g.id in per_group]
    return project_out(db, p, me) | {
        "groups": groups,
        "ungrouped": per_group.get(None, (0,))[0],
        "labels": [{"id": x.id, "name": x.name, "color": x.color, "files": used.get(x.id, 0)} for x in p.labels],
    }


class Skeleton(BaseModel):
    points: list[str] = Field(min_length=1, max_length=200)
    edges: list[tuple[int, int]] = Field(default=[], max_length=1000)


class ProjectEdit(BaseModel, extra="forbid"):
    pitch: tuple[Annotated[float, Field(ge=30, le=500)], Annotated[float, Field(ge=100, le=2000)]] | None = None
    skeleton: Skeleton | None = None
    name: str | None = Field(None, max_length=120)
    review: bool | None = None
    keep_groups: bool | None = None
    draft: bool | None = None
    voice_type: str | None = Field(None, pattern="^(speech|health|clip|sounds)$")


@router.patch("/projects/{pid}")
def edit(pid: int, body: ProjectEdit, me: Owner, db: Db):
    p = get_project(db, me, pid)
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(422, "Give the project a name.")
        p.name = body.name.strip()
    if body.voice_type and p.kind == "voice":
        p.voice_type = body.voice_type
    for k in ("review", "keep_groups"):
        if getattr(body, k) is not None:
            setattr(p, k, getattr(body, k))
    if "skeleton" in body.model_fields_set and p.kind == "image":
        k = body.skeleton
        if k and any(not 0 <= i < len(k.points) for e in k.edges for i in e):
            raise HTTPException(422, "A line joins a point that does not exist.")
        p.skeleton = k and {"points": [x.strip()[:40] for x in k.points], "edges": [list(e) for e in k.edges]}
    if body.pitch:
        if body.pitch[1] < body.pitch[0] * 1.5:
            raise HTTPException(422, "The highest pitch must be well above the lowest.")
        p.pitch = list(body.pitch)
    if body.draft is False:
        p.draft = False
    db.commit()
    return project_out(db, p, me)


class Confirm(BaseModel):
    name: str


@router.post("/projects/{pid}/delete")
def remove(pid: int, body: Confirm, me: Owner, db: Db):
    p = get_project(db, me, pid)
    if not p.draft and body.name.strip() != p.name:
        raise HTTPException(422, "Type the project's name exactly to delete it.")
    db.delete(p)
    db.commit()
    media.drop_folder(config.PROJECTS_DIR / str(pid))
    return {"ok": True}


@router.post("/projects/{pid}/files")
def upload(pid: int, me: Owner, db: Db, files: list[UploadFile] = File(), meta: str = Form("[]")):
    p = get_project(db, me, pid)
    try:
        info = json.loads(meta)
        assert isinstance(info, list)
    except (ValueError, AssertionError, RecursionError):
        raise HTTPException(422, "The file list could not be read.") from None
    added, same, skipped, labels = 0, 0, [], []
    default = db.scalar(select(Group).where(Group.project_id == pid).order_by(Group.position).limit(1))

    def note(name: str, item: Item | None, why: str | None):
        nonlocal added, same
        if why:
            skipped.append({"name": name, "why": why})
        elif item:
            added += 1
            if not p.draft:
                place(item)
        else:
            same += 1

    def place(item: Item):
        nonlocal default
        want = (item.path.rsplit("/", 1)[-1] or "").strip()[:160]
        find = lambda: next((g for g in db.scalars(select(Group).where(Group.project_id == pid)) if g.name == want), None) if want else default  # noqa: E731
        g = find()
        if not g:  # two people may add the same folder at the same moment, so look again while holding the project
            db.execute(select(Project.id).where(Project.id == pid).with_for_update())
            g = find()
        if not g:
            g = Group(project_id=pid, name=(want or "New files")[:160], position=(db.scalar(select(func.max(Group.position)).where(Group.project_id == pid)) or 0) + 1)
            db.add(g)
            db.flush()
            default = default or g
        item.group_id = g.id

    for i, f in enumerate(files):
        m = info[i] if i < len(info) and isinstance(info[i], dict) else {}
        full = media.clean_folder(str(m.get("path") or f.filename or "file"))
        name = full.rsplit("/", 1)[-1] or "file"
        folder = full.rsplit("/", 1)[0] if "/" in full else ""
        ext = Path(name).suffix.lower().lstrip(".")
        tmp = config.TMP_DIR / f"up-{random.getrandbits(96):x}"
        try:
            with tmp.open("wb") as out:
                shutil.copyfileobj(f.file, out, 1 << 20)
            if ext == "zip":
                media.add_zip(db, p, tmp, name, note, labels)
            elif media.is_note(name):
                pass
            elif ext in media.LABEL_EXT:
                media.keep_labels(p, tmp, name)
                labels.append(name)
            else:
                note(name, media.add_file(db, p, tmp, name, folder, m.get("mtime") if isinstance(m.get("mtime"), (int, float)) else None), None)
        except media.Skip as e:
            skipped.append({"name": name, "why": str(e)})
        except MemoryError:
            skipped.append({"name": name, "why": "The file needs more memory than is free."})
        finally:
            tmp.unlink(missing_ok=True)
        db.commit()  # keep what has arrived, even if a later file fails
    return {"added": added, "same": same, "skipped": skipped, "label_files": labels}


class Mode(BaseModel):
    mode: str = Field(pattern="^(folder|date|name)$")


@router.post("/projects/{pid}/regroup")
def regroup(pid: int, body: Mode, me: Owner, db: Db):
    p = get_project(db, me, pid)
    media.regroup(db, p, body.mode)
    db.commit()
    db.refresh(p)
    return detail(pid, me, db)


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)


@router.post("/projects/{pid}/groups", status_code=201)
def add_group(pid: int, body: GroupIn, me: Owner, db: Db):
    get_project(db, me, pid)
    g = Group(project_id=pid, name=body.name.strip() or "New group", position=(db.scalar(select(func.max(Group.position)).where(Group.project_id == pid)) or 0) + 1)
    db.add(g)
    db.commit()
    return {"id": g.id, "name": g.name}


class GroupEdit(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=160)
    assignee_id: int | None = None


def person(db, uid: int | None) -> int | None:
    if uid is None:
        return None
    u = db.get(User, uid)
    if not u or not u.active:
        raise HTTPException(422, "This person cannot be given files.")
    return u.id


@router.patch("/groups/{gid}")
def edit_group(gid: int, body: GroupEdit, me: Owner, db: Db):
    g = db.get(Group, gid)
    if not g:
        raise HTTPException(404, "This group does not exist.")
    if body.name:
        g.name = body.name.strip() or g.name
    if "assignee_id" in body.model_fields_set:
        g.assignee_id = person(db, body.assignee_id)
        # Giving out a whole group replaces earlier choices for single files in it.
        db.execute(update(Item).where(Item.group_id == gid).values(assignee_id=None))
        db.execute(update(Item).where(Item.group_id == gid, Item.second_id == g.assignee_id).values(second_id=None))
    db.commit()
    return {"id": g.id, "name": g.name, "assignee_id": g.assignee_id}


@router.delete("/groups/{gid}")
def remove_group(gid: int, me: Owner, db: Db, move_to: int | None = None):
    g = db.get(Group, gid)
    if not g:
        raise HTTPException(404, "This group does not exist.")
    has = db.scalar(select(func.count()).select_from(Item).where(Item.group_id == gid))
    if has:
        to = db.get(Group, move_to) if move_to else None
        if not to or to.project_id != g.project_id or to.id == gid:
            raise HTTPException(409, "Choose a group to move these files to first.")
        db.execute(update(Item).where(Item.group_id == gid).values(group_id=to.id))
    db.delete(g)
    db.commit()
    return {"ok": True}


class Share(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=200)


@router.post("/projects/{pid}/share")
def share(pid: int, body: Share, me: Owner, db: Db):
    """Shares the files that are not finished yet evenly, keeping neighbours together."""
    get_project(db, me, pid)
    ids = list(dict.fromkeys(person(db, u) for u in body.user_ids))
    items = db.scalars(select(Item).outerjoin(Group, Group.id == Item.group_id).where(Item.project_id == pid)
                       .order_by(Group.position, Item.name, Item.id)).all()
    group_owner = {g.id: g.assignee_id for g in db.scalars(select(Group).where(Group.project_id == pid))}
    for i in items:  # finished work stays with the person who did it
        if i.status in ("review", "done", "progress"):
            i.assignee_id = i.assignee_id or group_owner.get(i.group_id)
    todo = [i for i in items if i.status == "todo"]
    for g in db.scalars(select(Group).where(Group.project_id == pid)):
        g.assignee_id = None
    for n, i in enumerate(todo):
        i.assignee_id = ids[n * len(ids) // len(todo)]
        if i.second_id == i.assignee_id:
            i.second_id = None
    db.commit()
    return {"shared": len(todo), "people": len(ids)}


@router.get("/projects/{pid}/team")
def team(pid: int, me: Owner, db: Db):
    get_project(db, me, pid)
    who = func.coalesce(Item.assignee_id, Group.assignee_id)
    rows = db.execute(select(who, Item.group_id, Group.name, func.count(), func.sum(case((Item.status.in_(("review", "done")), 1), else_=0)))
                      .outerjoin(Group, Group.id == Item.group_id).where(Item.project_id == pid).group_by(who, Item.group_id, Group.name)).all()
    out: dict[int | None, dict] = {}
    for u, _, gname, n, d in rows:
        o = out.setdefault(u, {"files": 0, "labelled": 0, "groups": []})
        o["files"] += n
        o["labelled"] += d or 0
        o["groups"].append(gname or "No group")
    waiting = db.scalar(select(func.count()).select_from(Item).where(Item.project_id == pid, Item.status == "review"))
    twice = db.scalar(select(func.count()).select_from(Item).where(Item.project_id == pid, Item.second_id.is_not(None)))
    return {"work": {str(k): v for k, v in out.items() if k is not None}, "unassigned": out.get(None, {"files": 0})["files"], "waiting": waiting, "twice": twice}


class LabelIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(pattern="^#[0-9A-Fa-f]{6}$")


@router.put("/projects/{pid}/labels")
def set_labels(pid: int, body: list[LabelIn], me: Owner, db: Db, force: bool = False):
    p = get_project(db, me, pid)
    names = [" ".join(x.name.split()) for x in body]
    if any(not n for n in names) or len({n.lower() for n in names}) != len(names):
        raise HTTPException(422, "Each label needs its own name.")
    old = {x.id: x for x in p.labels}
    gone = [x for i, x in old.items() if i not in {b.id for b in body}]
    if gone and not force:
        n = db.scalar(select(func.count()).select_from(Annotation).where(Annotation.label_id.in_([x.id for x in gone])))
        if n:
            raise HTTPException(409, f"{n} annotations use a label you removed. They would lose their label.")
    for x in gone:
        db.delete(x)
    db.flush()
    for pos, (b, n) in enumerate(zip(body, names)):
        x = old.get(b.id) if b.id else None
        if not x:
            x = Label(project_id=pid)
            db.add(x)
        x.name, x.color, x.position = n, b.color.upper(), pos
    db.commit()
    db.refresh(p)
    return [{"id": x.id, "name": x.name, "color": x.color} for x in p.labels]


def finish_status(p: Project) -> str:
    return "review" if p.review else "done"


def log(db, item: Item, user: User, kind: str) -> None:
    db.add(Event(item_id=item.id, user_id=user.id, kind=kind))
