"""Database tables for every phase."""
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def fk(target: str, cascade: bool = True, **kw):
    return mapped_column(ForeignKey(target, ondelete="CASCADE" if cascade else "SET NULL"), index=True, **kw)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    role: Mapped[str] = mapped_column(String(12))  # owner, reviewer, annotator
    pw: Mapped[str] = mapped_column(String(200))
    theme: Mapped[str] = mapped_column(String(12), default="orange")
    match_system: Mapped[bool] = mapped_column(default=False)
    keys: Mapped[dict] = mapped_column(JSON, default=dict)  # changed shortcuts
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Login(Base):
    __tablename__ = "logins"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = fk("users.id")
    created_at: Mapped[datetime] = mapped_column(default=now)
    seen_at: Mapped[datetime] = mapped_column(default=now)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(8))  # image, voice
    voice_type: Mapped[str | None] = mapped_column(String(12))  # speech, health, clip, sounds
    draft: Mapped[bool] = mapped_column(default=False)
    review: Mapped[bool] = mapped_column(default=True)
    keep_groups: Mapped[bool] = mapped_column(default=True)
    skeleton: Mapped[dict | None] = mapped_column(JSON)
    pitch: Mapped[list | None] = mapped_column(JSON)  # lowest and highest pitch looked for, in Hz
    ai: Mapped[str | None] = mapped_column(String(8))  # who may send files to an AI service: none, owner (also when empty), team
    ai_rules: Mapped[str | None] = mapped_column(Text)  # the labelling rules a model is given
    created_by: Mapped[int | None] = fk("users.id", False)
    created_at: Mapped[datetime] = mapped_column(default=now)
    opened_at: Mapped[datetime] = mapped_column(default=now)
    groups: Mapped[list["Group"]] = relationship(order_by="Group.position", cascade="all, delete-orphan", passive_deletes=True)
    labels: Mapped[list["Label"]] = relationship(order_by="Label.position", cascade="all, delete-orphan", passive_deletes=True)


class Group(Base):
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = fk("projects.id")
    name: Mapped[str] = mapped_column(String(160))
    position: Mapped[int] = mapped_column(default=0)
    assignee_id: Mapped[int | None] = fk("users.id", False)


class Label(Base):
    __tablename__ = "labels"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = fk("projects.id")
    name: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(9))
    position: Mapped[int] = mapped_column(default=0)


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (Index("ix_items_project_status", "project_id", "status"), Index("ix_items_project_sha", "project_id", "sha"))
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = fk("projects.id")
    group_id: Mapped[int | None] = fk("groups.id", False)
    name: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(String(1000), default="")  # folder it came from
    key: Mapped[str] = mapped_column(String(40))  # file name on disk
    ext: Mapped[str] = mapped_column(String(8))
    display: Mapped[str | None] = mapped_column(String(48))  # browser-friendly copy, if the original needs one
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    sha: Mapped[str] = mapped_column(String(64))
    width: Mapped[int | None]
    height: Mapped[int | None]
    duration: Mapped[float | None]
    rate: Mapped[int | None]
    channels: Mapped[int | None]
    peaks: Mapped[list | None] = mapped_column(JSON)  # tiny outline for cards
    taken_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(10), default="todo")  # todo, progress, review, done
    rev: Mapped[int] = mapped_column(default=0)
    assignee_id: Mapped[int | None] = fk("users.id", False)
    second_id: Mapped[int | None] = fk("users.id", False)  # labels the same file separately
    second_status: Mapped[str] = mapped_column(String(10), default="todo")
    second_rev: Mapped[int] = mapped_column(default=0)
    split: Mapped[str | None] = mapped_column(String(5))  # train, val, test
    created_at: Mapped[datetime] = mapped_column(default=now)
    group: Mapped[Group | None] = relationship()


class Annotation(Base):
    __tablename__ = "annotations"
    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[int] = fk("items.id")
    turn: Mapped[int] = mapped_column(default=1)  # 1 = main labels, 2 = the second person's
    label_id: Mapped[int | None] = fk("labels.id", False)
    kind: Mapped[str] = mapped_column(String(10))
    data: Mapped[dict] = mapped_column(JSON)
    text: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(8), default="person")  # person, import, smart, ai
    created_by: Mapped[int | None] = fk("users.id", False)
    created_at: Mapped[datetime] = mapped_column(default=now)
    changed_by: Mapped[int | None] = fk("users.id", False)
    changed_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("item_id", "turn", "uid"),)


class Version(Base):
    """A frozen copy of a project's files and labels, with the augmented copies."""
    __tablename__ = "versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = fk("projects.id")
    number: Mapped[int]
    status: Mapped[str] = mapped_column(String(8), default="making")  # making, ready, failed
    progress: Mapped[float] = mapped_column(default=0)
    message: Mapped[str | None] = mapped_column(String(300))
    recipe: Mapped[dict] = mapped_column(JSON)
    counts: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[int | None] = fk("users.id", False)
    created_at: Mapped[datetime] = mapped_column(default=now)
    __table_args__ = (UniqueConstraint("project_id", "number"),)


class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = fk("items.id")
    user_id: Mapped[int | None] = fk("users.id", False)
    text: Mapped[str] = mapped_column(Text)
    x: Mapped[float | None]
    y: Mapped[float | None]
    t: Mapped[float | None]
    resolved: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = fk("items.id")
    user_id: Mapped[int | None] = fk("users.id", False)
    kind: Mapped[str] = mapped_column(String(12))  # started, finished, approved, sent_back, reopened, opened
    at: Mapped[datetime] = mapped_column(default=now)


class AiKey(Base):
    __tablename__ = "ai_keys"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = fk("users.id")
    provider: Mapped[str] = mapped_column(String(12))  # claude, openai, gemini, local
    secret: Mapped[str] = mapped_column(Text, default="")  # encrypted
    model: Mapped[str] = mapped_column(String(120), default="")
    url: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(default=False)
    known: Mapped[list | None] = mapped_column(JSON)  # the models this key can use


class AiRun(Base):
    __tablename__ = "ai_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = fk("projects.id")
    user_id: Mapped[int | None] = fk("users.id", False)
    mode: Mapped[str] = mapped_column(String(8))  # suggest, review, sample
    provider: Mapped[str] = mapped_column(String(12))
    model: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(10), default="working")
    total: Mapped[int] = mapped_column(default=0)
    finished: Mapped[int] = mapped_column(default=0)
    tokens_in: Mapped[int] = mapped_column(default=0)
    tokens_out: Mapped[int] = mapped_column(default=0)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Suggestion(Base):
    __tablename__ = "suggestions"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = fk("ai_runs.id")
    item_id: Mapped[int] = fk("items.id")
    kind: Mapped[str] = mapped_column(String(10))  # add, change, relabel, remove
    target: Mapped[str | None] = mapped_column(String(36))  # uid of the label it talks about
    data: Mapped[dict | None] = mapped_column(JSON)
    title: Mapped[str] = mapped_column(String(200), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(10), default="open")  # open, accepted, rejected
    decided_by: Mapped[int | None] = fk("users.id", False)
    decided_at: Mapped[datetime | None]


# Never hand out the number of something that was deleted: folders and links are built from these.
for _t in Base.metadata.tables.values():
    if "id" in _t.c:
        _t.dialect_options["sqlite"]["autoincrement"] = True
