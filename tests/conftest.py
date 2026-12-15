"""Configura um ambiente isolado (banco e pastas temporárias) ANTES de importar o app."""
import os
import shutil
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="certs_tests_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["STORAGE_DIR"] = str(_TMP / "storage")
os.environ["SAMPLE_CERTS_DIR"] = str(_TMP / "sample_certs")
os.environ["SCHEDULER_ENABLED"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal, reset_db  # noqa: E402


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture()
def db():
    """Sessão com banco vazio (sem seed)."""
    reset_db()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def api():
    """Cliente HTTP com o app recém-iniciado (seed + verificação de startup)."""
    reset_db()
    from app.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture()
def client_by_name(api):
    def find(fragment: str) -> dict:
        return next(c for c in api.get("/api/clients").json() if fragment in c["name"])

    return find
