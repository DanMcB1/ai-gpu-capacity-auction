"""SQLite engine helpers. The database file is created and seeded on first run."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "auction.db"

_engine = None


def database_url() -> str:
    return os.environ.get("AUCTION_DB_URL", f"sqlite:///{DEFAULT_DB}")


def make_engine(url: str):
    kwargs: dict = {"connect_args": {"check_same_thread": False}}
    if ":memory:" in url or url == "sqlite://":
        kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def get_engine():
    global _engine
    if _engine is None:
        _engine = make_engine(database_url())
    return _engine


def set_engine(engine) -> None:
    global _engine
    _engine = engine


def init_db(engine=None, seed: bool = True) -> None:
    engine = engine or get_engine()
    from api import models  # noqa: F401  (register tables)

    SQLModel.metadata.create_all(engine)
    if seed:
        from api.seed import seed_if_empty

        with Session(engine) as session:
            seed_if_empty(session)


def get_session():
    with Session(get_engine()) as session:
        yield session
