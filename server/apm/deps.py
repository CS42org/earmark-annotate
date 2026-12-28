"""Who is asking, and what they may see."""
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import ColumnElement, or_, select, true
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .models import Group, Item, Login, Project, User, now
from .security import token_hash

Db = Annotated[Session, Depends(get_db)]
COOKIE = "apm_session"


def find_login(request: Request, db: Session) -> tuple[Login, User] | None:
    raw = request.cookies.get(COOKIE)
    if not raw:
        return None
    login = db.get(Login, token_hash(raw))
    if not login:
        return None
    t = now()
    idle = t - login.seen_at > timedelta(minutes=config.IDLE_MINUTES)
    user = db.get(User, login.user_id)
    if idle or t - login.created_at > timedelta(hours=config.SESSION_HOURS) or not user or not user.active:
        db.delete(login)
        db.commit()
        return None
    return login, user


def current_user(request: Request, db: Db) -> User:
    found = find_login(request, db)
    if not found:
        raise HTTPException(401, "Please sign in.")
    login, user = found
    # Background checks carry this header, so they never keep an unattended screen signed in.
    if request.headers.get("x-apm-background") != "1" and now() - login.seen_at > timedelta(seconds=15):
        login.seen_at = now()
        db.commit()
    return user


Me = Annotated[User, Depends(current_user)]


def owner(me: Me) -> User:
    if me.role != "owner":
        raise HTTPException(403, "Only the owner can do this.")
    return me


def checker(me: Me) -> User:
    if me.role not in ("owner", "reviewer"):
        raise HTTPException(403, "Only a reviewer or the owner can do this.")
    return me


Owner = Annotated[User, Depends(owner)]
Checker = Annotated[User, Depends(checker)]


def may_see(user: User) -> ColumnElement[bool]:
    """Filter for the files a person may open. Annotators only see what they were given."""
    if user.role != "annotator":
        return true()
    given_groups = select(Group.id).where(Group.assignee_id == user.id)
    return or_(
        Item.assignee_id == user.id,
        Item.second_id == user.id,
        (Item.assignee_id.is_(None)) & (Item.group_id.in_(given_groups)),
    )


def get_project(db: Session, user: User, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p and p.draft and user.role != "owner":
        p = None
    if p and user.role == "annotator" and not db.scalar(select(Item.id).where(Item.project_id == p.id, may_see(user)).limit(1)):
        p = None
    if not p:
        raise HTTPException(404, "This project does not exist, or it was not shared with you.")
    return p


def get_item(db: Session, user: User, item_id: int) -> Item:
    it = db.scalar(select(Item).where(Item.id == item_id, may_see(user)))
    if not it:
        raise HTTPException(404, "This file does not exist, or it was not shared with you.")
    return it


def turn_of(user: User, item: Item) -> int:
    """1 for the main labels, 2 when this person is the second labeller of the file."""
    return 2 if item.second_id == user.id else 1
