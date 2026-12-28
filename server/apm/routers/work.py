"""Labels, comments, checking and agreement."""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update

from ..deps import Checker, Db, Me, Owner, get_item, get_project, may_see, turn_of
from ..guard import Route
from ..models import AiRun, Annotation, Comment, Event, Group, Item, Label, Project, Suggestion, User, now
from ..shapes import IMAGE_KINDS, VOICE_KINDS, BadShape, clean, iou, overlap
from .items import item_out, set_status
from .projects import finish_status, log, person

router = APIRouter(route_class=Route)


class AnnIn(BaseModel):
    uid: str = Field(min_length=6, max_length=36, pattern=r"^[A-Za-z0-9_-]+$")
    kind: str
    label_id: int | None = None
    data: dict = {}
    text: str | None = Field(None, max_length=20_000)
    source: Literal["person", "import", "smart", "ai"] = "person"


class LabelsIn(BaseModel):
    rev: int
    anns: list[AnnIn] = Field(max_length=20_000)


def ann_out(a: Annotation) -> dict:
    return {"uid": a.uid, "kind": a.kind, "label_id": a.label_id, "data": a.data, "text": a.text, "source": a.source,
            "created_by": a.created_by, "created_at": a.created_at, "changed_by": a.changed_by, "changed_at": a.changed_at}


def anns_of(db, item: Item, turn: int) -> list[Annotation]:
    return list(db.scalars(select(Annotation).where(Annotation.item_id == item.id, Annotation.turn == turn).order_by(Annotation.id)))


def author_of(db, item: Item) -> int | None:
    """Who did the main labels: the last person to finish the file, or whoever made most of its labels."""
    who = db.scalar(select(Event.user_id).where(Event.item_id == item.id, Event.kind == "finished").order_by(Event.id.desc()).limit(1))
    return who or db.scalar(select(Annotation.created_by).where(Annotation.item_id == item.id, Annotation.turn == 1).group_by(Annotation.created_by).order_by(func.count().desc()).limit(1))


def comment_out(c: Comment) -> dict:
    return {"id": c.id, "user_id": c.user_id, "text": c.text, "x": c.x, "y": c.y, "t": c.t, "resolved": c.resolved, "created_at": c.created_at}


def bundle(db, me: User, item: Item, turn: int | None = None) -> dict:
    mine = turn_of(me, item)
    turn = turn if turn and me.role != "annotator" else mine
    project = db.get(Project, item.project_id)
    ev = db.execute(select(Event.user_id, Event.kind, Event.at).where(Event.item_id == item.id).order_by(Event.id.desc()).limit(12)).all() if mine == 1 else []
    cs = db.scalars(select(Comment).where(Comment.item_id == item.id).order_by(Comment.id)) if mine == 1 else []
    return {"item": item_out(item, me), "turn": turn, "rev": item.rev if turn == 1 else item.second_rev,
            "anns": [ann_out(a) for a in anns_of(db, item, turn)], "comments": [comment_out(c) for c in cs],
            "events": [{"user_id": u, "kind": k, "at": t} for u, k, t in reversed(ev)], "author_id": author_of(db, item),
            "second": me.role != "annotator" and item.second_id is not None and item.second_status == "done",
            "can_approve": me.role == "owner" or (me.role == "reviewer" and author_of(db, item) != me.id), "review": project.review}


@router.get("/items/{iid}/work")
def work(iid: int, me: Me, db: Db, turn: int | None = None, looking: bool = False):
    item = get_item(db, me, iid)
    if looking and me.role != "annotator" and item.status == "review" and turn_of(me, item) == 1:
        last = db.scalar(select(Event).where(Event.item_id == iid).order_by(Event.id.desc()).limit(1))
        if not last or last.kind != "opened" or last.user_id != me.id:
            log(db, item, me, "opened")
            db.commit()
    return bundle(db, me, item, turn if turn in (1, 2) else None)


def write(db, me: User, item: Item, turn: int, anns: list[AnnIn], valid: set[int], kinds: tuple[str, ...]) -> bool:
    """Brings the stored labels in line with the list, keeping who made each one. Returns whether anything changed."""
    old = {a.uid: a for a in anns_of(db, item, turn)}
    if len({a.uid for a in anns}) != len(anns):
        raise HTTPException(422, "Two labels have the same id.")
    changed = False
    for a in anns:
        if a.kind not in kinds:
            raise HTTPException(422, "This kind of label does not fit this project.")
        if a.label_id is not None and a.label_id not in valid:
            raise HTTPException(409, "A label was removed from this project. Open the file again.")
        try:
            data = clean(a.kind, a.data, item.width, item.height, item.duration)
        except BadShape as e:
            raise HTTPException(422, str(e)) from None
        text = (a.text or "").strip() or None
        x = old.pop(a.uid, None)
        if x is None:
            db.add(Annotation(uid=a.uid, item_id=item.id, turn=turn, kind=a.kind, label_id=a.label_id, data=data, text=text, source=a.source, created_by=me.id))
            changed = True
        elif (x.kind, x.label_id, x.data, x.text, x.source) != (a.kind, a.label_id, data, text, a.source):
            x.kind, x.label_id, x.data, x.text, x.source, x.changed_by, x.changed_at = a.kind, a.label_id, data, text, a.source, me.id, now()
            changed = True
    for x in old.values():
        db.delete(x)
        changed = True
    return changed


@router.put("/items/{iid}/labels")
def save(iid: int, body: LabelsIn, me: Me, db: Db):
    item = get_item(db, me, iid)
    turn = turn_of(me, item)
    project = db.get(Project, item.project_id)
    col = Item.rev if turn == 1 else Item.second_rev
    # Only one save can move a given revision forward, even if two arrive together.
    if not db.execute(update(Item).where(Item.id == iid, col == body.rev).values({col: col + 1}).execution_options(synchronize_session=False)).rowcount:
        raise HTTPException(409, "Someone else changed this file. Your last change was not saved.")
    db.refresh(item)
    valid = {x.id for x in project.labels}
    changed = write(db, me, item, turn, body.anns, valid, IMAGE_KINDS if project.kind == "image" else VOICE_KINDS)
    if changed:
        status = item.status if turn == 1 else item.second_status
        # A finished file that its labeller changes needs checking again. A reviewer's own fixes do not reopen it.
        if status == "todo" or (status in ("review", "done") and me.role == "annotator"):
            set_status(db, project, item, me, "progress")
    db.commit()
    return {"rev": item.rev if turn == 1 else item.second_rev, "status": item.status if turn == 1 else item.second_status}


@router.post("/items/{iid}/finish")
def finish(iid: int, me: Me, db: Db):
    item = get_item(db, me, iid)
    project = db.get(Project, item.project_id)
    alone = db.scalar(select(func.count()).select_from(User).where(User.active)) == 1
    if turn_of(me, item) == 2:
        item.second_status = "done"
    elif item.status != "done" or me.role == "annotator":
        set_status(db, project, item, me, "done" if alone else finish_status(project))
        # suggestions nobody used are not waiting any more
        db.execute(update(Suggestion).where(Suggestion.item_id == iid, Suggestion.state == "open", Suggestion.run_id.in_(select(AiRun.id).where(AiRun.mode == "suggest"))).values(state="rejected", decided_by=me.id, decided_at=now()).execution_options(synchronize_session=False))
    db.commit()
    return item_out(item, me)


class Verdict(BaseModel):
    ok: bool


@router.post("/items/{iid}/verdict")
def verdict(iid: int, body: Verdict, me: Checker, db: Db):
    item = get_item(db, me, iid)
    if item.status != "review":
        raise HTTPException(409, "This file is not waiting for review.")
    if me.role != "owner" and author_of(db, item) == me.id:
        raise HTTPException(403, "You labelled this file, so someone else checks it.")
    item.status = "done" if body.ok else "progress"
    log(db, item, me, "approved" if body.ok else "sent_back")
    if body.ok:
        db.execute(update(Comment).where(Comment.item_id == iid).values(resolved=True))
    db.commit()
    return item_out(item, me)


@router.get("/projects/{pid}/review")
def queue(pid: int, me: Checker, db: Db, also: int | None = None):
    """Files waiting for review. "also" adds one more file, so two people's labels can be compared at any time."""
    p = get_project(db, me, pid)
    waiting = or_(Item.status == "review", Item.id == also) if also else Item.status == "review"
    rows = db.scalars(select(Item).outerjoin(Group, Group.id == Item.group_id).where(Item.project_id == pid, waiting).order_by(Group.position, Item.name, Item.id).limit(2000)).all()
    n = dict(db.execute(select(Annotation.item_id, func.count()).join(Item).where(Item.project_id == pid, waiting, Annotation.turn == 1).group_by(Annotation.item_id)).all())
    today = dict(db.execute(select(Event.kind, func.count()).join(Item).where(Item.project_id == pid, Event.user_id == me.id, Event.at > now() - timedelta(hours=16), Event.kind.in_(("approved", "sent_back"))).group_by(Event.kind)).all())
    last = select(func.max(Event.id)).join(Item).where(Item.project_id == pid, waiting, Event.kind == "finished").group_by(Event.item_id)
    who = dict(db.execute(select(Event.item_id, Event.user_id).where(Event.id.in_(last))).all())
    return {"kind": p.kind, "items": [item_out(i) | {"labels": n.get(i.id, 0), "author_id": who.get(i.id)} for i in rows],
            "approved": today.get("approved", 0), "sent_back": today.get("sent_back", 0)}


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    x: float | None = Field(None, ge=0, le=1e6)
    y: float | None = Field(None, ge=0, le=1e6)
    t: float | None = Field(None, ge=0, le=1e7)


@router.post("/items/{iid}/comments", status_code=201)
def add_comment(iid: int, body: CommentIn, me: Me, db: Db):
    item = get_item(db, me, iid)
    if turn_of(me, item) == 2:
        raise HTTPException(403, "Comments are off while two people label this file on their own.")
    c = Comment(item_id=item.id, user_id=me.id, text=body.text.strip(), x=body.x, y=body.y, t=body.t)
    db.add(c)
    db.commit()
    return comment_out(c)


class CommentEdit(BaseModel):
    text: str | None = Field(None, min_length=1, max_length=2000)
    resolved: bool | None = None


def my_comment(db, me: User, cid: int, edit: bool) -> Comment:
    c = db.get(Comment, cid)
    if not c:
        raise HTTPException(404, "This comment was removed.")
    if turn_of(me, get_item(db, me, c.item_id)) == 2:
        raise HTTPException(404, "This comment was removed.")
    if edit and c.user_id != me.id and me.role != "owner":
        raise HTTPException(403, "Only the person who wrote it can change it.")
    return c


@router.patch("/comments/{cid}")
def edit_comment(cid: int, body: CommentEdit, me: Me, db: Db):
    c = my_comment(db, me, cid, body.text is not None)
    if body.text is not None:
        c.text = body.text.strip()
    if body.resolved is not None:
        c.resolved = body.resolved
    db.commit()
    return comment_out(c)


@router.delete("/comments/{cid}")
def delete_comment(cid: int, me: Me, db: Db):
    db.delete(my_comment(db, me, cid, True))
    db.commit()
    return {"ok": True}


@router.get("/projects/{pid}/tags")
def tags(pid: int, me: Me, db: Db):
    """Whole-file tags already used here, most used first."""
    get_project(db, me, pid)
    n = func.count()
    return list(db.scalars(select(Annotation.text).join(Item).where(Item.project_id == pid, may_see(me), Annotation.kind == "tag", Annotation.text.is_not(None)).group_by(Annotation.text).order_by(n.desc()).limit(40)))


# ---- two people, the same files
class Twice(BaseModel):
    user_id: int | None = None
    share: float = Field(0.1, gt=0, le=1)


@router.post("/projects/{pid}/twice")
def twice(pid: int, body: Twice, me: Owner, db: Db):
    """Gives a spread-out part of the files to a second person, who cannot see the first person's labels."""
    get_project(db, me, pid)
    if body.user_id is None:  # stop: files the second person has not started are released
        n = db.execute(update(Item).where(Item.project_id == pid, Item.second_id.is_not(None), Item.second_status == "todo").values(second_id=None)).rowcount
        db.commit()
        return {"files": n}
    who = person(db, body.user_id)
    rows = db.execute(select(Item, Group.assignee_id).outerjoin(Group, Group.id == Item.group_id).where(Item.project_id == pid).order_by(Group.position, Item.name, Item.id)).all()
    free = [i for i, g in rows if i.second_id is None and (i.assignee_id or g) != who and i.status in ("todo", "progress", "review", "done")]
    want = max(1, round(len(rows) * body.share)) - sum(1 for i, _ in rows if i.second_id == who)
    if want <= 0 or not free:
        raise HTTPException(409, "This person already has that many of these files, or labels them all as the first person.")
    want = min(want, len(free))
    for k in range(want):
        i = free[k * len(free) // want]
        i.second_id, i.second_status = who, "todo"
    db.commit()
    return {"files": want}


def compare(kind: str, voice_type: str | None, item: Item, one: list[Annotation], two: list[Annotation]) -> tuple[int, int]:
    """(matching labels, all labels) for one file. Same label, and the same place within half."""
    pairs = []
    left, right = [a for a in one if a.kind != "flag"], [a for a in two if a.kind != "flag"]
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            if a.label_id != b.label_id or (a.kind == "tag") != (b.kind == "tag"):
                continue
            if a.kind == "tag":
                s = 1.0 if (a.text or "").lower() == (b.text or "").lower() else 0
            elif kind == "voice":
                s = overlap(a.data, b.data) if a.kind == b.kind else 0
            elif a.kind in ("line", "key") or b.kind in ("line", "key"):
                s = near(a, b, item) if a.kind == b.kind else 0
            else:
                s = iou((a.kind, a.data), (b.kind, b.data), item.width, item.height)
            if s >= 0.5:
                pairs.append((s, i, j))
    used_i, used_j, hit = set(), set(), 0
    for s, i, j in sorted(pairs, reverse=True):
        if i not in used_i and j not in used_j:
            used_i.add(i)
            used_j.add(j)
            hit += 1
    return hit, len(left) + len(right) - hit


def near(a: Annotation, b: Annotation, item: Item) -> float:
    """Points and lines agree when they are, on average, within 5% of the image size."""
    p, q = a.data["pts"], b.data["pts"]
    if a.kind == "key" and len(p) != len(q):
        return 0
    size = max(item.width, item.height) * 0.05
    d = [min(((x[0] - y[0]) ** 2 + (x[1] - y[1]) ** 2) ** 0.5 for y in q) for x in p] if a.kind == "line" else [((x[0] - y[0]) ** 2 + (x[1] - y[1]) ** 2) ** 0.5 for x, y in zip(p, q) if x[2:] != [0] and y[2:] != [0]]
    return 1.0 if d and sum(d) / len(d) <= size else 0


@router.get("/projects/{pid}/agreement")
def agreement(pid: int, me: Checker, db: Db):
    p = get_project(db, me, pid)
    rows = db.scalars(select(Item).where(Item.project_id == pid, Item.second_id.is_not(None)).order_by(Item.name)).all()
    ready = [i for i in rows if i.second_status == "done" and i.status in ("review", "done")]
    hit = total = 0
    files = []
    for i in ready:
        h, t = compare(p.kind, p.voice_type, i, anns_of(db, i, 1), anns_of(db, i, 2))
        hit, total = hit + h, total + t
        files.append({"id": i.id, "name": i.name, "same": h, "all": t, "second_id": i.second_id})
    files.sort(key=lambda f: f["same"] / f["all"] if f["all"] else 1)
    return {"given": len(rows), "ready": len(ready), "same": hit, "all": total, "files": files[:200]}


@router.post("/items/{iid}/use-second")
def use_second(iid: int, me: Checker, db: Db):
    """Keeps the second person's labels as the main ones."""
    item = get_item(db, me, iid)
    two = anns_of(db, item, 2)
    if item.second_status != "done":
        raise HTTPException(409, "The second person has not finished this file.")
    for a in anns_of(db, item, 1):
        db.delete(a)
    db.flush()
    for a in two:
        db.add(Annotation(uid=a.uid, item_id=iid, turn=1, kind=a.kind, label_id=a.label_id, data=a.data, text=a.text, source=a.source, created_by=a.created_by, created_at=a.created_at, changed_by=a.changed_by, changed_at=a.changed_at))
    item.rev += 1
    db.commit()
    return {"rev": item.rev}
