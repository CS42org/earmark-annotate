"""Works through files in the background, and keeps what the model said."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import delete, select, update

from ..db import SessionLocal
from ..media import Skip
from ..models import AiKey, AiRun, Annotation, Item, Project, Suggestion
from ..security import decrypt
from . import claude
from .ask import Job, can_check, disagree, found, fresh, questions
from .base import Trouble
from .others import Gemini, Local, OpenAI

log = logging.getLogger("apm")
SERVICES = {"claude": claude, "openai": OpenAI, "gemini": Gemini, "local": Local}
AT_ONCE = {"local": 1}
_stop: dict[int, threading.Event] = {}


def tidy() -> None:
    """Runs that were cut off when the app closed."""
    with SessionLocal() as db:
        db.execute(update(AiRun).where(AiRun.state == "working").values(state="stopped", error="The app was closed before this was finished."))
        db.commit()


def begin(run_id: int, connection: dict) -> None:
    _stop[run_id] = threading.Event()
    threading.Thread(target=_work, args=(run_id, connection), daemon=True, name=f"ai-{run_id}").start()


def halt(run_id: int | None = None) -> None:
    for k, e in list(_stop.items()):
        if run_id in (None, k):
            e.set()


def connection(db, row: AiKey, url: str) -> dict:
    model = next((m for m in row.known or [] if m["id"] == row.model), {"id": row.model, "sees": True, "hears": False})
    return {"provider": row.provider, "key": decrypt(row.secret) if row.secret else "", "url": url, "model": model}


def _work(run_id: int, c: dict) -> None:
    stop, svc, lock = _stop[run_id], SERVICES[c["provider"]], threading.Lock()
    bad: list[dict] = []
    files: list[dict] = []
    done: list[int] = []
    row_of_bad = [0]
    end = {"state": "done", "error": None}
    try:
        with SessionLocal() as db:
            run = db.get(AiRun, run_id)
            p = db.get(Project, run.project_id)
            ids = run.result["ids"]
            job = Job(run.mode, p.kind, p.voice_type, [(x.id, x.name) for x in p.labels], p.ai_rules or "", svc.FRAME, bool(c["model"].get("hears")), lambda w, h: svc.size(c["model"]["id"], w, h))

        def one(iid: int) -> None:
            if stop.is_set():
                return
            try:
                got, tokens_in, tokens_out = _ask(job, svc, c, iid)
            except Trouble as e:
                with lock:
                    bad.append({"id": iid, "why": str(e)})
                    row_of_bad[0] += 1
                    if e.final or row_of_bad[0] >= 5:
                        end.update(state="failed", error=str(e))
                        stop.set()
                got, tokens_in, tokens_out = None, 0, 0
            except (Skip, OSError, ValueError):
                with lock:
                    bad.append({"id": iid, "why": "This file could not be read."})
                got, tokens_in, tokens_out = None, 0, 0
            else:
                with lock:
                    row_of_bad[0] = 0
                    done.append(iid)
            with lock, SessionLocal() as db:
                db.execute(update(AiRun).where(AiRun.id == run_id).values(finished=AiRun.finished + 1, tokens_in=AiRun.tokens_in + tokens_in, tokens_out=AiRun.tokens_out + tokens_out))
                if got is not None and db.get(Item, iid):
                    if job.mode == "sample":
                        files.append(got)
                    else:
                        old = select(AiRun.id).where(AiRun.mode == job.mode, AiRun.id != run_id)
                        db.execute(delete(Suggestion).where(Suggestion.item_id == iid, Suggestion.state == "open", Suggestion.run_id.in_(old)).execution_options(synchronize_session=False))
                        db.add_all(Suggestion(run_id=run_id, item_id=iid, **s) for s in got)
                db.commit()

        with ThreadPoolExecutor(AT_ONCE.get(c["provider"], 4)) as pool:
            list(pool.map(one, ids))
        if stop.is_set() and end["state"] == "done":
            end.update(state="stopped")
    except Exception:
        log.exception("AI run %s stopped", run_id)
        end.update(state="failed", error="Something went wrong in the app. What was finished is kept.")
    finally:
        with SessionLocal() as db:
            run = db.get(AiRun, run_id)
            if run:
                run.state, run.error = end["state"], end["error"]
                run.result = {**run.result, "done": sorted(done), "bad": bad[:200], **({"files": files} if files else {})}
                db.commit()
        _stop.pop(run_id, None)


def _ask(job: Job, svc, c: dict, iid: int) -> tuple[object, int, int]:
    from ..routers.work import compare

    with SessionLocal() as db:
        item = db.get(Item, iid)
        if not item:
            raise OSError("gone")
        anns = can_check(job.kind, job.type, list(db.scalars(select(Annotation).where(Annotation.item_id == iid, Annotation.turn == 1).order_by(Annotation.id))))
    asked = questions(job, item, anns)  # a sample question never shows the person's labels
    out, tokens_in, tokens_out = [], 0, 0
    for q in asked:
        a = svc.ask(c["key"], c["url"], c["model"], q.system, q.parts, q.schema)
        tokens_in, tokens_out = tokens_in + a.tokens_in, tokens_out + a.tokens_out
        out += disagree(job, item, anns, q, a.text) if job.mode == "review" else found(job, item, q, a.text)
    if job.mode == "review":
        return out, tokens_in, tokens_out
    if job.mode == "suggest":
        name = dict(job.labels)
        return [{"kind": "add", "target": None, "data": n | {"was": None}, "title": name[n["label_id"]], "reason": ""} for n in fresh(out, anns, item, job.type == "clip")], tokens_in, tokens_out
    mine = [Annotation(kind="seg" if a.kind == "freq" else a.kind, label_id=a.label_id, data=a.data, text=None) for a in anns]
    same, total = compare(job.kind, job.type, item, mine, [Annotation(kind=n["kind"], label_id=n["label_id"], data=n["data"], text=None) for n in out])
    return {"id": iid, "same": same, "all": total}, tokens_in, tokens_out
