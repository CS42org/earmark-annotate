from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from . import config

_sqlite = config.DATABASE_URL.startswith("sqlite")
engine = create_engine(
    config.DATABASE_URL,
    pool_pre_ping=True,
    **({"connect_args": {"check_same_thread": False, "timeout": 30}} if _sqlite else {}),
)

if _sqlite:

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _):
        cur = conn.cursor()
        for p in ("journal_mode=WAL", "foreign_keys=ON", "synchronous=NORMAL", "busy_timeout=30000"):
            cur.execute(f"PRAGMA {p}")
        cur.close()


class Base(DeclarativeBase):
    pass


SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


def add_new_columns(engine) -> None:
    """A newer version of the app may store more about something. The data already there is kept as it is."""
    have = inspect(engine)
    with engine.begin() as c:
        for t in Base.metadata.sorted_tables:
            known = {x["name"] for x in have.get_columns(t.name)}
            for col in t.columns:
                if col.name not in known:
                    c.execute(text(f'ALTER TABLE {t.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'))
