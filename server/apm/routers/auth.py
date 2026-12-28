from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from .. import config, smart
from ..deps import COOKIE, Db, Me, Owner, find_login
from ..guard import Route
from ..models import Login, Setting, User, now
from ..security import DUMMY, Throttle, check_password, clean_code, hash_password, new_recovery_code, new_token, token_hash

router = APIRouter(route_class=Route)
throttle = Throttle()
THEMES = ("orange", "snowy", "night", "midnight", "forest", "dusk")
ROLES = ("owner", "reviewer", "annotator")


def user_out(u: User, private: bool = False) -> dict:
    d = {"id": u.id, "name": u.name, "role": u.role, "theme": u.theme, "active": u.active}
    if private:
        d |= {"match_system": u.match_system, "keys": u.keys or {}}
    return d


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not name or len(name) > 60:
        raise HTTPException(422, "Enter a name of up to 60 letters.")
    return name


def check_new_password(pw: str) -> str:
    if len(pw) < 8:
        raise HTTPException(422, "Use at least 8 characters for the password.")
    if len(pw) > 200:
        raise HTTPException(422, "The password is too long.")
    return pw


def sign_in(db, response: Response, user: User) -> None:
    raw, hashed = new_token()
    db.execute(delete(Login).where(Login.created_at < now() - timedelta(hours=config.SESSION_HOURS)))
    db.add(Login(token=hashed, user_id=user.id))
    db.commit()
    response.set_cookie(COOKIE, raw, httponly=True, samesite="strict", secure=config.SECURE_COOKIE, path="/")


def set_recovery(db, user: User) -> str:
    code = new_recovery_code()
    db.merge(Setting(key=f"recovery:{user.id}", value=hash_password(clean_code(code))))
    return code


@router.get("/auth/state")
def state(request: Request, db: Db):
    found = find_login(request, db)
    has_people = bool(db.scalar(select(func.count()).select_from(User)))
    people = db.scalars(select(User).where(User.active).order_by(User.id)).all() if config.LOCAL or found else []
    return {
        "setup": not has_people,
        "needs_code": bool(config.SETUP_CODE) and not has_people,
        "local": config.LOCAL,
        "idle_minutes": config.IDLE_MINUTES,
        "me": user_out(found[1], True) if found else None,
        "people": [user_out(u) for u in people],
        "smart": {"select": smart.have("select"), "speech": smart.have("speech")} if found else None,
    }


class Setup(BaseModel):
    name: str
    password: str
    code: str = ""


@router.post("/auth/setup")
def setup(body: Setup, response: Response, db: Db):
    if db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(409, "The app is already set up.")
    if not config.LOCAL and not config.SETUP_CODE:
        raise HTTPException(403, "Set APM_SETUP_CODE on the server first.")
    if config.SETUP_CODE:
        if throttle.wait("setup"):
            raise HTTPException(429, "Too many tries. Wait a little and try again.")
        if clean_code(body.code) != clean_code(config.SETUP_CODE):
            throttle.fail("setup")
            raise HTTPException(403, "The setup code is not right.")
    u = User(name=clean_name(body.name), role="owner", pw=hash_password(check_new_password(body.password)))
    db.add(u)
    db.flush()
    code = set_recovery(db, u)
    sign_in(db, response, u)
    return {"me": user_out(u, True), "recovery_code": code}


class SignIn(BaseModel):
    name: str
    password: str


@router.post("/auth/signin")
def signin(body: SignIn, request: Request, response: Response, db: Db):
    name = " ".join(body.name.split())
    key = f"{name.lower()}|{request.client.host if request.client else ''}"
    if w := throttle.wait(key):
        raise HTTPException(429, f"Too many wrong passwords. Try again in {w} seconds.")
    u = db.scalar(select(User).where(func.lower(User.name) == name.lower(), User.active))
    if not check_password(body.password[:200], u.pw if u else DUMMY) or not u:
        throttle.fail(key)
        raise HTTPException(401, "That password is not right." if config.LOCAL else "That name or password is not right.")
    throttle.ok(key)
    if old := request.cookies.get(COOKIE):
        db.execute(delete(Login).where(Login.token == token_hash(old)))
    sign_in(db, response, u)
    return {"me": user_out(u, True)}


@router.post("/auth/signout")
def signout(request: Request, response: Response, db: Db):
    if raw := request.cookies.get(COOKIE):
        db.execute(delete(Login).where(Login.token == token_hash(raw)))
        db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class Recover(BaseModel):
    name: str
    code: str
    password: str


@router.post("/auth/recover")
def recover(body: Recover, request: Request, response: Response, db: Db):
    key = f"recover|{request.client.host if request.client else ''}"
    if w := throttle.wait(key):
        raise HTTPException(429, f"Too many tries. Try again in {w} seconds.")
    u = db.scalar(select(User).where(func.lower(User.name) == " ".join(body.name.split()).lower(), User.role == "owner", User.active))
    s = db.get(Setting, f"recovery:{u.id}") if u else None
    if not check_password(clean_code(body.code)[:100], s.value if s else DUMMY) or not s:
        throttle.fail(key)
        raise HTTPException(403, "That recovery code is not right.")
    u.pw = hash_password(check_new_password(body.password))
    throttle.ok(key)
    db.execute(delete(Login).where(Login.user_id == u.id))
    code = set_recovery(db, u)
    sign_in(db, response, u)
    return {"me": user_out(u, True), "recovery_code": code}


@router.post("/auth/active")
def active(me: Me):
    """Sent while someone is using the app, so it does not lock."""
    return {"ok": True}


class MeIn(BaseModel):
    theme: str | None = None
    match_system: bool | None = None
    keys: dict[str, str] | None = None


@router.patch("/me")
def update_me(body: MeIn, me: Me, db: Db):
    if body.theme is not None:
        if body.theme not in THEMES:
            raise HTTPException(422, "That theme does not exist.")
        me.theme = body.theme
    if body.match_system is not None:
        me.match_system = body.match_system
    if body.keys is not None:
        if len(body.keys) > 100 or any(len(k) > 60 or len(v) > 40 for k, v in body.keys.items()):
            raise HTTPException(422, "Those shortcuts cannot be saved.")
        me.keys = body.keys
    db.commit()
    return user_out(me, True)


class NewPassword(BaseModel):
    old: str = ""
    new: str


@router.post("/me/password")
def my_password(body: NewPassword, request: Request, me: Me, db: Db):
    key = f"own|{me.id}"
    if w := throttle.wait(key):
        raise HTTPException(429, f"Too many wrong passwords. Try again in {w} seconds.")
    if not check_password(body.old[:200], me.pw):
        throttle.fail(key)
        raise HTTPException(403, "Your current password is not right.")
    throttle.ok(key)
    me.pw = hash_password(check_new_password(body.new))
    db.execute(delete(Login).where(Login.user_id == me.id, Login.token != token_hash(request.cookies.get(COOKIE, ""))))
    db.commit()
    return {"ok": True}


@router.get("/people")
def people(me: Me, db: Db, everyone: bool = False):
    q = select(User).order_by(User.id)
    if not (everyone and me.role == "owner"):
        q = q.where(User.active)
    return [user_out(u) for u in db.scalars(q)]


class PersonIn(BaseModel):
    name: str
    role: str = Field(pattern="^(owner|reviewer|annotator)$")
    password: str


@router.post("/people", status_code=201)
def add_person(body: PersonIn, me: Owner, db: Db):
    name = clean_name(body.name)
    if db.scalar(select(User.id).where(func.lower(User.name) == name.lower())):
        raise HTTPException(409, "Someone already has that name.")
    n = db.scalar(select(func.count()).select_from(User)) or 0
    u = User(name=name, role=body.role, pw=hash_password(check_new_password(body.password)), theme=THEMES[n % len(THEMES)])
    db.add(u)
    db.commit()
    return user_out(u)


class PersonEdit(BaseModel):
    name: str | None = None
    role: str | None = Field(None, pattern="^(owner|reviewer|annotator)$")
    active: bool | None = None
    password: str | None = None


@router.patch("/people/{user_id}")
def edit_person(user_id: int, body: PersonEdit, me: Owner, db: Db):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "This person does not exist.")
    loses_owner = u.role == "owner" and u.active and ((body.role and body.role != "owner") or body.active is False)
    if loses_owner and (db.scalar(select(func.count()).select_from(User).where(User.role == "owner", User.active)) or 0) < 2:
        raise HTTPException(409, "The app needs at least one owner. Make someone else an owner first.")
    if body.name is not None:
        name = clean_name(body.name)
        if db.scalar(select(User.id).where(func.lower(User.name) == name.lower(), User.id != u.id)):
            raise HTTPException(409, "Someone already has that name.")
        u.name = name
    if body.role:
        u.role = body.role
    if body.password is not None:
        u.pw = hash_password(check_new_password(body.password))
    if body.active is not None:
        u.active = body.active
    if body.password is not None or body.active is False:
        db.execute(delete(Login).where(Login.user_id == u.id))
    db.commit()
    return user_out(u)
