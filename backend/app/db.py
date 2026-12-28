from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def _make():
    url = settings().database_url
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 60})

        @event.listens_for(eng, "connect")
        def _pragma(conn, _):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")

        return eng
    return create_engine(url, pool_pre_ping=True, pool_size=10)


engine = _make()
SessionLocal = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def utcnow() -> datetime:
    """Naive UTC: every timestamp column in the database uses it."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


LOCKED = ("predictions", "outcomes", "odds_quotes", "projection_log", "prop_records", "prop_results")
# The original prediction and its graded outcome can never be changed, even by a bug in this app.
_SQLITE_LOCK = """CREATE TRIGGER IF NOT EXISTS {t}_no_{op} BEFORE {op} ON {t}
BEGIN SELECT RAISE(ABORT, '{t} are immutable'); END"""
_PG_FN = """CREATE OR REPLACE FUNCTION fieldhouse_immutable() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '% are immutable', TG_TABLE_NAME; END $$ LANGUAGE plpgsql"""


def init_db():
    from . import models  # noqa: F401

    Base.metadata.create_all(engine)
    with engine.begin() as c:
        if engine.dialect.name == "sqlite":
            for t in LOCKED:
                for op in ("UPDATE", "DELETE"):
                    c.execute(text(_SQLITE_LOCK.format(t=t, op=op)))
        else:
            c.execute(text(_PG_FN))
            for t in LOCKED:
                c.execute(text(f"DROP TRIGGER IF EXISTS {t}_lock ON {t}"))
                c.execute(text(f"CREATE TRIGGER {t}_lock BEFORE UPDATE OR DELETE ON {t} "
                               "FOR EACH ROW EXECUTE FUNCTION fieldhouse_immutable()"))


def upsert(s, model, rows: list[dict], chunk: int = 400, protect: str | None = None):
    """Insert-or-update on the primary key, same code for SQLite and PostgreSQL.

    protect: name of a yes/no column. Stored rows where it is true are left as they are.
    """
    if not rows:
        return 0
    from sqlalchemy.dialects import postgresql, sqlite

    ins = (sqlite if engine.dialect.name == "sqlite" else postgresql).insert
    pk = [c.name for c in model.__table__.primary_key]
    # Postgres refuses to touch the same key twice in one statement.
    rows = list({tuple(r[k] for k in pk): r for r in rows}.values())
    cols = [c for c in rows[0] if c not in pk]
    for i in range(0, len(rows), chunk):
        st = ins(model).values(rows[i:i + chunk])
        st = st.on_conflict_do_update(index_elements=pk, set_={c: st.excluded[c] for c in cols},
                                       where=getattr(model, protect).is_(False) if protect else None) if cols \
            else st.on_conflict_do_nothing(index_elements=pk)
        s.execute(st)
    return len(rows)
