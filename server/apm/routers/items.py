from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from .. import media
from ..deps import Db, Me, get_item, get_project, may_see, turn_of
from ..guard import Route
from ..models import AiRun, Annotation, Group, Item, Project, Suggestion, User, now
from .projects import finish_status, log, person

router = APIRouter(route_class=Route)


def item_out(i: Item, me: User | None = None) -> dict:
    d = {"id": i.id, "name": i.name, "group_id": i.group_id, "status": i.status, "width": i.width, "height": i.height, "duration": i.duration,
         "rate": i.rate, "channels": i.channels, "peaks": i.peaks, "size": i.size, "assignee_id": i.assignee_id, "second_id": i.second_id,
         "taken_at": i.taken_at, "v": i.key[:8], "split": i.split}
    if me and turn_of(me, i) == 2:
        d["status"], d["second"] = i.second_status, True
    return d


def filtered(pid: int, me: User, group: int | None, status: str | None, q: str | None, label: int | None, mine: bool):
    w = [Item.project_id == pid, may_see(me)]
    if group is not None:
        w.append(Item.group_id == group if group else Item.group_id.is_(None))
    if status == "suggested":
        w.append(Item.id.in_(select(Suggestion.item_id).join(AiRun).where(AiRun.mode == "suggest", Suggestion.state == "open")))
        w += [Item.status.in_(("todo", "progress")), or_(Item.second_id.is_(None), Item.second_id != me.id)]
    elif status:
        w.append(Item.status == status)
    if q:
        w.append(Item.name.ilike("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))
    if label:
        w.append(Item.id.in_(select(Annotation.item_id).where(Annotation.label_id == label, Annotation.turn == 1)))
    if mine:
        g = select(Group.id).where(Group.assignee_id == me.id)
        w.append((Item.assignee_id == me.id) | (Item.second_id == me.id) | (Item.assignee_id.is_(None) & Item.group_id.in_(g)))
    return w


@router.get("/projects/{pid}/items")
def items(pid: int, me: Me, db: Db, group: int | None = None, status: str | None = None, q: str | None = None, label: int | None = None,
          mine: bool = False, offset: int = 0, limit: int = 120):
    get_project(db, me, pid)
    w = filtered(pid, me, group, status, q, label, mine)
    total = db.scalar(select(func.count()).select_from(Item).where(*w))
    rows = db.scalars(select(Item).outerjoin(Group, Group.id == Item.group_id).where(*w).order_by(Group.position, Item.name, Item.id)
                      .offset(max(0, offset)).limit(min(500, max(1, limit)))).all()
    have = dict(db.execute(select(Annotation.item_id, func.count()).where(Annotation.item_id.in_([r.id for r in rows]), Annotation.turn == 1).group_by(Annotation.item_id)).all())
    return {"total": total, "items": [item_out(i, me) | {"labels": have.get(i.id, 0)} for i in rows]}


@router.get("/projects/{pid}/order")
def order(pid: int, me: Me, db: Db, group: int | None = None, status: str | None = None, q: str | None = None, label: int | None = None, mine: bool = False):
    """Every matching file id in order, for next and previous."""
    get_project(db, me, pid)
    return list(db.scalars(select(Item.id).outerjoin(Group, Group.id == Item.group_id).where(*filtered(pid, me, group, status, q, label, mine))
                           .order_by(Group.position, Item.name, Item.id)))


class Bulk(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100_000)
    group_id: int | None = None
    status: str | None = Field(None, pattern="^(todo|progress|review|done)$")
    assignee_id: int | None = None


@router.post("/projects/{pid}/bulk")
def bulk(pid: int, body: Bulk, me: Me, db: Db):
    p = get_project(db, me, pid)
    f = body.model_fields_set
    if me.role != "owner" and ({"group_id", "assignee_id"} & f):
        raise HTTPException(403, "Only the owner can move files or give them to someone.")
    if me.role == "annotator" and body.status == "done" and p.review:
        raise HTTPException(403, "A reviewer marks files as done in this project.")
    if "group_id" in f and body.group_id is not None:
        g = db.get(Group, body.group_id)
        if not g or g.project_id != pid:
            raise HTTPException(422, "This group is not in the project.")
    who = person(db, body.assignee_id) if "assignee_id" in f else None
    n = 0
    for k in range(0, len(body.ids), 500):
        for i in db.scalars(select(Item).where(Item.project_id == pid, Item.id.in_(body.ids[k : k + 500]), may_see(me))):
            n += 1
            if "group_id" in f:
                i.group_id = body.group_id
            if "assignee_id" in f:
                i.assignee_id = who
                if i.second_id == who:
                    i.second_id = None
            if body.status:
                set_status(db, p, i, me, body.status)
    db.commit()
    return {"changed": n}


def set_status(db, p: Project, i: Item, me: User, status: str) -> None:
    if turn_of(me, i) == 2:
        i.second_status = "done" if status in ("review", "done") else status
        return
    if status == i.status:
        return
    kind = {"todo": "reopened", "progress": "started" if i.status == "todo" else "reopened", "review": "finished",
            "done": "approved" if i.status == "review" and me.role != "annotator" else "finished"}[status]
    i.status = status
    log(db, i, me, kind)


@router.post("/projects/{pid}/remove-files")
def remove_files(pid: int, body: Bulk, me: Me, db: Db):
    get_project(db, me, pid)
    if me.role != "owner":
        raise HTTPException(403, "Only the owner can remove files.")
    n = 0
    for k in range(0, len(body.ids), 500):
        for i in db.scalars(select(Item).where(Item.project_id == pid, Item.id.in_(body.ids[k : k + 500]))):
            media.remove_files(i)
            db.delete(i)
            n += 1
    db.commit()
    return {"removed": n}


@router.get("/items/{iid}")
def one(iid: int, me: Me, db: Db):
    return item_out(get_item(db, me, iid), me)


TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "wav": "audio/wav", "mp3": "audio/mpeg",
         "flac": "audio/flac", "m4a": "audio/mp4", "ogg": "audio/ogg", "bmp": "image/bmp", "tif": "image/tiff", "tiff": "image/tiff"}


@router.get("/items/{iid}/file")
def content(iid: int, me: Me, db: Db):
    path = media.display_path(get_item(db, me, iid))
    if not path.exists():
        raise HTTPException(410, "This file is missing from the data folder.")
    return FileResponse(path, media_type=TYPES.get(path.suffix[1:], "application/octet-stream"), headers={"Cache-Control": "private, no-cache"})


@router.get("/items/{iid}/thumb")
def thumb(iid: int, me: Me, db: Db):
    path = media.thumb_path(get_item(db, me, iid))
    if not path.exists():
        raise HTTPException(404, "There is no small picture for this file.")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=600"})
