"""Engine, sessão e inicialização automática do banco SQLite."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

_is_sqlite = settings.database_url.startswith("sqlite")

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Data/hora atual em UTC, sem tzinfo (formato armazenado no SQLite)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ensure_sqlite_dir() -> None:
    if not _is_sqlite:
        return
    path = settings.database_url.split("sqlite:///", 1)[-1]
    if path and path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)


def init_db() -> None:
    """Cria as tabelas, se ainda não existirem."""
    _ensure_sqlite_dir()
    from . import models  # noqa: F401  (registra os modelos no metadata)

    Base.metadata.create_all(bind=engine)


def reset_db() -> None:
    """Apaga e recria todas as tabelas (usado pelos testes)."""
    _ensure_sqlite_dir()
    from . import models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
