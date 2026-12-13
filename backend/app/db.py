import uuid
from collections.abc import Generator
from datetime import datetime, timezone

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import DATABASE_URL, STATE_DIR


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    # Use timezone-naive UTC consistently across SQLite and PostgreSQL.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


def build_engine(url: str):
    if url.startswith("sqlite"):
        options = {"check_same_thread": False, "timeout": 20}
        kwargs = {"poolclass": StaticPool} if url.endswith((":memory:", "://")) else {}
        database = create_engine(url, connect_args=options, **kwargs)

        @event.listens_for(database, "connect")
        def sqlite_settings(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=20000")
    else:
        database = create_engine(url, pool_pre_ping=True)
    return database


if DATABASE_URL.startswith("sqlite") and str(STATE_DIR.as_posix()) in DATABASE_URL:
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
engine = build_engine(DATABASE_URL)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def create_dev_schema() -> None:
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(connection)


def get_db() -> Generator[Session]:
    with SessionLocal() as db:
        yield db
