"""AI connections, suggestions, and checking labels with a model."""
import secrets
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, exists, func, or_, select, update

from .. import config
from ..ai import prices
from ..guard import Route
from ..ai import run as worker
from ..ai.ask import PIECE, possible, sends
from ..ai.base import Trouble
from ..deps import Db, Me, Owner, get_item, get_project, may_see, turn_of
from ..models import AiKey, AiRun, Annotation, Group, Item, Project, Suggestion, User, now
from ..security import decrypt, encrypt
from .items import item_out, set_status

router = APIRouter(route_class=Route)
Service = Literal["claude", "openai", "gemini", "local"]
HERE = ("127.0.0.1", "localhost", "::1")
OLLAMA = "http://127.0.0.1:11434"
NOTES = {
    "claude": "Claude Opus 5.6 and Fable 5.2 keep what you send for 30 days. If a safety check stops the model you chose, another Claude model may answer.",
    "openai": "The app asks OpenAI not to store the request.",
    "gemini": "The app asks Google not to store the request. With a free Gemini key, Google may use what you send to improve its products.",
    "local": "",
}


# ---- connections
def shared_url(db) -> str:
    """Where the model on this computer listens. The owner sets it for everyone."""
    return db.scalar(select(AiKey.url).join(User).where(AiKey.provider == "local", AiKey.url != "", User.role == "owner", User.active).limit(1)) or ""


def leaves(provider: str, url: str) -> bool:
    return provider != "local" or (urlsplit(url).hostname or "") not in HERE


def key_out(db, k: AiKey) -> dict:
    key = decrypt(k.secret) if k.secret else ""
    return {"id": k.provider, "tail": key[-4:] if len(key) > 12 else "", "model": k.model, "active": k.active, "url": shared_url(db) if k.provider == "local" else "",
            "models": [{**m, "price": prices.of(k.provider, m["id"])} for m in k.known or []], "lost": bool(k.secret and not key)}


def mine(db, me: User) -> list[AiKey]:
    return list(db.scalars(select(AiKey).where(AiKey.user_id == me.id).order_by(AiKey.id)))


@router.get("/ai")
def connections(me: Me, db: Db):
    return {"mine": [key_out(db, k) for k in mine(db, me)], "local_url": shared_url(db) or OLLAMA, "local_ready": bool(shared_url(db)), "prices": prices.CHECKED, "notes": NOTES}


class Connect(BaseModel):
    key: str | None = Field(None, min_length=8, max_length=400, pattern=r"^[\x21-\x7e]+$")
    url: str | None = Field(None, max_length=300)
    model: str | None = Field(None, max_length=120)
    active: Literal[True] | None = None


def clean_url(url: str) -> str:
    u = urlsplit(url.strip().rstrip("/"))
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme not in ("http", "https") or not u.hostname or port == -1 or u.username or u.path or u.query or u.fragment:
        raise HTTPException(422, f"Write the address like this: {OLLAMA}")
    return url.strip().rstrip("/")


@router.put("/ai/{service}")
def connect(service: Service, body: Connect, me: Me, db: Db):
    """Saves a key and checks it by asking for the list of models, which costs nothing."""
    row = db.scalar(select(AiKey).where(AiKey.user_id == me.id, AiKey.provider == service))
    svc = worker.SERVICES[service]
    if body.key or body.url is not None or (service == "local" and not row):
        url = ""
        if service == "local":
            if body.url is not None and me.role != "owner":
                raise HTTPException(403, f"Only the owner sets the address of the model on {config.HERE}.")
            url = clean_url(body.url) if body.url is not None else shared_url(db)
            if not url:
                raise HTTPException(409, f"The owner has not connected a model on {config.HERE} yet.")
        elif not body.key:
            raise HTTPException(422, "Paste your key.")
        db.close()  # the service can take a moment to answer
        try:
            known = svc.models(body.key or "", url)
        except Trouble as e:
            raise HTTPException(422, str(e)) from None
        if not known:
            raise HTTPException(422, "Ollama has no models yet. Add one in Ollama first." if service == "local" else f"{svc.NAME} offers no model to this key that can look at images.")
        row = db.scalar(select(AiKey).where(AiKey.user_id == me.id, AiKey.provider == service))
        if not row:
            row = AiKey(user_id=me.id, provider=service)
            db.add(row)
        ids = [m["id"] for m in known]
        row.known, row.secret = known, encrypt(body.key) if body.key else ""
        row.url = url if service == "local" and me.role == "owner" else ""
        row.model = row.model if row.model in ids else svc.FIRST if svc.FIRST in ids else ids[0]
        body.active = True
    if not row:
        raise HTTPException(404, "This service is not connected.")
    if body.model:
        if body.model not in [m["id"] for m in row.known or []]:
            raise HTTPException(422, "This key cannot use that model.")
        row.model = body.model
    if body.active:
        for k in mine(db, me):
            k.active = k.provider == service
        row.active = True
    db.commit()
    return connections(me, db)


@router.delete("/ai/{service}")
def disconnect(service: Service, me: Me, db: Db):
    rows = mine(db, me)
    for k in rows:
        if k.provider == service:
            db.delete(k)
            if k.active and (other := next((x for x in rows if x is not k), None)):
                other.active = True
    db.commit()
    return connections(me, db)


# ---- a project's AI page
def active(db, me: User) -> AiKey | None:
    k = db.scalar(select(AiKey).where(AiKey.user_id == me.id, AiKey.active))
    return k if k and (k.provider != "local" or shared_url(db)) else None


def allowed(p: Project, me: User, out: bool) -> str | None:
    """Why this person may not send this project's files away, or None."""
    who = p.ai or "owner"
    if not out or who == "team" or (who == "owner" and me.role == "owner"):
        return None
    return "The owner has turned off AI services for this project." if who == "none" else "Only the owner can send files from this project to an AI service."


def main_only(me: User):
    """Files where this person does the main labels. A second labeller works without any help, so that the comparison stays fair."""
    return may_see(me), or_(Item.second_id.is_(None), Item.second_id != me.id)


def labelled(turn: int = 1):
    return exists().where(Annotation.item_id == Item.id, Annotation.turn == turn)


def pick(db, me: User, p: Project, body: "Plan") -> list[Item]:
    q = select(Item).outerjoin(Group, Group.id == Item.group_id).where(Item.project_id == p.id, *main_only(me)).order_by(Group.position, Item.name, Item.id)
    if body.items is not None:
        return list(db.scalars(q.where(Item.id.in_(body.items))))
    if body.mode == "suggest":
        q = q.where(Item.status.in_(("todo", "progress")), ~labelled())
        waiting = select(Suggestion.item_id).join(AiRun).where(AiRun.mode == "suggest", Suggestion.state == "open")
        q = q.where(Item.id.not_in(waiting))
    else:
        q = q.where(Item.status.in_(("review", "done")))
        if body.mode == "review":
            q = q.where(labelled())
    rows = list(db.scalars(q))
    if body.mode == "review" and not body.again:
        old = checked(db, p.id)
        rows = [i for i in rows if i.id not in old]
    if body.mode == "sample":  # only labels people made by themselves say anything about the model
        helped = set(db.scalars(select(Annotation.item_id).join(Item).where(Item.project_id == p.id, Annotation.source == "ai")))
        rows = [i for i in rows if i.id not in helped]
        n = min(body.limit or 20, len(rows))
        return [rows[k * len(rows) // n] for k in range(n)]  # spread over the whole project
    return rows[: body.limit] if body.limit else rows


def checked(db, pid: int) -> set[int]:
    return {i for r in db.scalars(select(AiRun.result).where(AiRun.project_id == pid, AiRun.mode == "review")) for i in (r or {}).get("done", [])}


class Plan(BaseModel):
    mode: Literal["suggest", "review", "sample"]
    limit: int | None = Field(None, ge=1, le=100_000)
    items: list[int] | None = Field(None, min_length=1, max_length=1000)
    again: bool = False


def weigh(db, svc, k: AiKey, p: Project, rows: list[Item], mode: str) -> tuple[int, int, int]:
    """Tokens in, and the least and most likely tokens out. Rough on purpose: the page says "about"."""
    ids, words, count = [i.id for i in rows], {}, {}
    for a in range(0, len(ids), 500):
        for iid, n, text in db.execute(select(Annotation.item_id, func.count(), func.coalesce(func.sum(func.length(Annotation.text)), 0)).where(Annotation.item_id.in_(ids[a : a + 500]), Annotation.turn == 1).group_by(Annotation.item_id)):
            count[iid], words[iid] = n, text
    fixed = 450 + sum(len(x.name) // 3 + 3 for x in p.labels) * 2 + len(p.ai_rules or "") // 3
    hears = next((m.get("hears") for m in k.known or [] if m["id"] == k.model), False)
    into = least = most = 0
    for i in rows:
        n = count.get(i.id, 0)
        into += fixed + (0 if mode != "review" else n * 25 + words.get(i.id, 0) // 2)
        if p.kind == "image":
            into += svc.tokens(k.model, i.width, i.height)
            least, most = least + 150, most + 2500
        else:
            into += round((i.duration or 0) * 32) if hears else 0
            talk = (i.duration or 0) * 8 if mode != "review" and p.voice_type == "speech" else 0
            pieces = max(1, round((i.duration or 0) / PIECE)) if hears else 1
            least, most = least + 100 + round(talk), most + 2500 * pieces + round(talk * 2)
    return into, least, most


def ready(db, me: User, p: Project, mode: str) -> tuple[AiKey, str, dict]:
    k = active(db, me)
    if not k:
        raise HTTPException(409, "Connect an AI service first.")
    url = shared_url(db) if k.provider == "local" else ""
    if why := allowed(p, me, leaves(k.provider, url)):
        raise HTTPException(403, why)
    if not p.labels:
        raise HTTPException(409, "Add at least one label to the project first.")
    c = worker.connection(db, k, url)
    if k.provider != "local" and not c["key"]:
        raise HTTPException(409, "Your saved key can no longer be read. Paste it again on the AI page.")
    if why := possible(mode, p.kind, p.voice_type, c["model"].get("sees", True), c["model"].get("hears", False)):
        raise HTTPException(409, why)
    return k, url, c


@router.post("/projects/{pid}/ai/plan")
def plan(pid: int, body: Plan, me: Me, db: Db):
    """What a run would send, where, and about what it would cost. Nothing is sent yet."""
    p = get_project(db, me, pid)
    k, url, c = ready(db, me, p, body.mode)
    rows = pick(db, me, p, body)
    svc = worker.SERVICES[k.provider]
    into, least, most = weigh(db, svc, k, p, rows, body.mode)
    return {"files": len(rows), "service": k.provider, "name": svc.NAME, "model": c["model"].get("name", k.model), "leaves": leaves(k.provider, url), "sends": sends(p.kind, c["model"].get("hears", False)),
            "low": prices.cost(k.provider, k.model, into, least), "high": prices.cost(k.provider, k.model, into, most), "note": NOTES[k.provider], "prices": prices.CHECKED}


@router.post("/projects/{pid}/ai/runs", status_code=201)
def start(pid: int, body: Plan, me: Me, db: Db):
    p = get_project(db, me, pid)
    k, _, c = ready(db, me, p, body.mode)
    rows = pick(db, me, p, body)
    if not rows:
        raise HTTPException(409, "There are no files for this right now.")
    busy = {i for x in db.scalars(select(AiRun.result).where(AiRun.project_id == pid, AiRun.state == "working")) for i in x["ids"]}
    if any(i.id in busy for i in rows):
        raise HTTPException(409, "A model is still working on these files. Wait for it, or stop it first.")
    r = AiRun(project_id=pid, user_id=me.id, mode=body.mode, provider=k.provider, model=k.model, total=len(rows), result={"ids": [i.id for i in rows]})
    db.add(r)
    db.commit()
    worker.begin(r.id, c)
    return run_out(r)


def run_out(r: AiRun) -> dict:
    res = r.result or {}
    return {"id": r.id, "mode": r.mode, "service": r.provider, "model": r.model, "state": r.state, "total": r.total, "finished": r.finished, "error": r.error, "at": r.created_at, "user_id": r.user_id,
            "cost": prices.cost(r.provider, r.model, r.tokens_in, r.tokens_out), "done": len(res.get("done", [])), "bad": len(res.get("bad", [])), "why": (res.get("bad") or [{}])[0].get("why")}


def my_run(db, me: User, rid: int) -> AiRun:
    r = db.get(AiRun, rid)
    if not r:
        raise HTTPException(404, "This run does not exist.")
    get_project(db, me, r.project_id)
    return r


@router.get("/ai/runs/{rid}")
def one_run(rid: int, me: Me, db: Db):
    return run_out(my_run(db, me, rid))


@router.post("/ai/runs/{rid}/stop")
def stop(rid: int, me: Me, db: Db):
    r = my_run(db, me, rid)
    if r.user_id != me.id and me.role != "owner":
        raise HTTPException(403, "Only the person who started it, or the owner, can stop it.")
    worker.halt(rid)
    return run_out(r)


def sug_out(s: Suggestion) -> dict:
    d = s.data or {}
    return {"id": s.id, "item_id": s.item_id, "kind": s.kind, "target": s.target, "title": s.title, "reason": s.reason, "state": s.state, "ann": {k: d.get(k) for k in ("kind", "label_id", "data", "text")}}


def current(s: Suggestion, now_: Annotation | None) -> bool:
    """Whether the label a suggestion talks about is still as the model saw it."""
    if s.kind == "add":
        return True
    w = (s.data or {}).get("was") or {}
    return now_ is not None and (now_.kind, now_.label_id, now_.data, now_.text) == (w.get("kind"), w.get("label_id"), w.get("data"), w.get("text"))


def waiting(db, me: User, pid: int) -> list[tuple[Suggestion, Item]]:
    rows = db.execute(select(Suggestion, Item).join(AiRun, AiRun.id == Suggestion.run_id).join(Item, Item.id == Suggestion.item_id).outerjoin(Group, Group.id == Item.group_id)
                      .where(Item.project_id == pid, AiRun.mode == "review", Suggestion.state == "open", *main_only(me)).order_by(Group.position, Item.name, Item.id, Suggestion.id).limit(2000)).all()
    have: dict[tuple[int, str], Annotation] = {}
    ids = sorted({i.id for _, i in rows})
    for a in range(0, len(ids), 500):
        for x in db.scalars(select(Annotation).where(Annotation.item_id.in_(ids[a : a + 500]), Annotation.turn == 1)):
            have[x.item_id, x.uid] = x
    return [(s, i) for s, i in rows if current(s, have.get((s.item_id, s.target)))]


@router.get("/projects/{pid}/ai")
def page(pid: int, me: Me, db: Db):
    p = get_project(db, me, pid)
    k = active(db, me)
    out = leaves(k.provider, shared_url(db)) if k else True
    model = next((m for m in (k.known if k else None) or [] if m["id"] == k.model), {"sees": True, "hears": False})
    rows = waiting(db, me, pid)
    last = db.scalar(select(AiRun).where(AiRun.project_id == pid).order_by((AiRun.state == "working").desc(), case((AiRun.state == "working", AiRun.total), else_=0).desc(), AiRun.id.desc()).limit(1))
    review = db.scalar(select(AiRun).where(AiRun.project_id == pid, AiRun.mode == "review").order_by(AiRun.id.desc()).limit(1))
    sample = next((r for r in db.scalars(select(AiRun).where(AiRun.project_id == pid, AiRun.mode == "sample", AiRun.state != "working").order_by(AiRun.id.desc()).limit(10)) if (r.result or {}).get("files")), None)
    count = lambda *w: db.scalar(select(func.count()).select_from(Item).where(Item.project_id == pid, *main_only(me), *w))  # noqa: E731
    s_out = None
    if sample:
        f = sample.result["files"]
        s_out = {"files": len(f), "agreed": sum(x["same"] == x["all"] for x in f), "same": sum(x["same"] for x in f), "all": sum(x["all"] for x in f), "model": sample.model, "service": sample.provider, "at": sample.created_at}
    suggested = db.scalar(select(func.count(func.distinct(Suggestion.item_id))).join(AiRun, AiRun.id == Suggestion.run_id).join(Item, Item.id == Suggestion.item_id).where(Item.project_id == pid, AiRun.mode == "suggest", Suggestion.state == "open", Item.status.in_(("todo", "progress")), *main_only(me)))
    return {"who": p.ai or "owner", "rules": p.ai_rules or "", "blocked": allowed(p, me, out), "service": k.provider if k else None, "leaves": out, "sends": sends(p.kind, model.get("hears", False)),
            "cannot": {m: possible(m, p.kind, p.voice_type, model.get("sees", True), model.get("hears", False)) for m in ("suggest", "review", "sample")} if k else {},
            "open": [sug_out(s) for s, _ in rows], "items": [item_out(i) for i in {i.id: i for _, i in rows}.values()], "run": run_out(last) if last else None, "review": run_out(review) if review else None, "sample": s_out,
            "counts": {"empty": count(Item.status.in_(("todo", "progress")), ~labelled()), "finished": count(Item.status.in_(("review", "done")), labelled()), "own": len(pick(db, me, p, Plan(mode="sample", limit=50))), "suggested": suggested}}


class Settings(BaseModel):
    who: Literal["none", "owner", "team"] | None = None
    rules: str | None = Field(None, max_length=4000)


@router.patch("/projects/{pid}/ai")
def settings(pid: int, body: Settings, me: Owner, db: Db):
    p = get_project(db, me, pid)
    if body.who:
        p.ai = body.who
    if body.rules is not None:
        p.ai_rules = body.rules.strip()
    db.commit()
    return {"who": p.ai or "owner", "rules": p.ai_rules or ""}


# ---- deciding
@router.get("/items/{iid}/suggestions")
def for_item(iid: int, me: Me, db: Db):
    """Labels suggested for a file that is being labelled."""
    item = get_item(db, me, iid)
    if turn_of(me, item) == 2:
        return []
    return [sug_out(s) for s in db.scalars(select(Suggestion).join(AiRun).where(Suggestion.item_id == iid, AiRun.mode == "suggest", Suggestion.state == "open").order_by(Suggestion.id))]


def my_suggestion(db, me: User, sid: int) -> tuple[Suggestion, Item]:
    s = db.get(Suggestion, sid)
    item = get_item(db, me, s.item_id) if s else None
    if not s or turn_of(me, item) == 2:
        raise HTTPException(404, "This suggestion is gone.")
    return s, item


class Decision(BaseModel):
    state: Literal["open", "accepted", "rejected"]


def decide(s: Suggestion, me: User, state: str) -> None:
    s.state, s.decided_by, s.decided_at = state, None if state == "open" else me.id, None if state == "open" else now()


@router.post("/suggestions/{sid}")
def mark(sid: int, body: Decision, me: Me, db: Db):
    """Remembers a decision. While someone is labelling, their own editor adds the label."""
    s, _ = my_suggestion(db, me, sid)
    decide(s, me, body.state)
    db.commit()
    return sug_out(s)


def touch(db, me: User, item: Item) -> None:
    db.execute(update(Item).where(Item.id == item.id).values(rev=Item.rev + 1).execution_options(synchronize_session=False))
    if me.role == "annotator" and item.status in ("review", "done"):
        set_status(db, db.get(Project, item.project_id), item, me, "progress")


def snap(a: Annotation) -> dict:
    return {"uid": a.uid, "kind": a.kind, "label_id": a.label_id, "data": a.data, "text": a.text, "source": a.source, "created_by": a.created_by}


def same(a: Annotation | None, d: dict | None) -> bool:
    return a is None if d is None else a is not None and all(getattr(a, k) == d[k] for k in ("kind", "label_id", "data", "text"))


@router.post("/suggestions/{sid}/use")
def use(sid: int, me: Me, db: Db):
    """Makes the change the model suggested."""
    s, item = my_suggestion(db, me, sid)
    a = db.scalar(select(Annotation).where(Annotation.item_id == item.id, Annotation.turn == 1, Annotation.uid == s.target)) if s.target else None
    if s.state != "open" or not current(s, a):
        raise HTTPException(409, "This label has changed since the model checked it.")
    d = s.data
    if d["label_id"] is not None and d["label_id"] not in {x.id for x in db.get(Project, item.project_id).labels}:
        raise HTTPException(409, "This label is no longer in the project.")
    before = snap(a) if a else None
    if s.kind == "remove":
        db.delete(a)
        after = None
    elif a:
        a.kind, a.label_id, a.data, a.text, a.source, a.changed_by, a.changed_at = d["kind"], d["label_id"], d["data"], d["text"], "ai", me.id, now()
        after = snap(a)
    else:
        a = Annotation(uid=secrets.token_hex(8), item_id=item.id, turn=1, kind=d["kind"], label_id=d["label_id"], data=d["data"], text=d["text"], source="ai", created_by=me.id)
        db.add(a)
        after = snap(a)
    s.data = {**d, "before": before, "after": after}
    decide(s, me, "accepted")
    touch(db, me, item)
    db.commit()
    return sug_out(s)


@router.post("/suggestions/{sid}/undo")
def undo(sid: int, me: Me, db: Db):
    s, item = my_suggestion(db, me, sid)
    if s.state == "accepted" and "after" in s.data:
        before, after = s.data["before"], s.data["after"]
        a = db.scalar(select(Annotation).where(Annotation.item_id == item.id, Annotation.turn == 1, Annotation.uid == (after or before)["uid"]))
        if not same(a, after):
            raise HTTPException(409, "This label was changed again, so it was left as it is.")
        if before is None:
            db.delete(a)
        elif a is None:
            db.add(Annotation(item_id=item.id, turn=1, changed_by=me.id, changed_at=now(), **before))
        else:
            for k, v in before.items():
                setattr(a, k, v)
        s.data = {k: v for k, v in s.data.items() if k not in ("before", "after")}
        touch(db, me, item)
    decide(s, me, "open")
    db.commit()
    return sug_out(s)
