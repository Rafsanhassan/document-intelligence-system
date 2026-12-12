import os
import sys
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="docintel_test_"))
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    "STORAGE_DIR": str(_TMP / "uploads"),
    "EMBEDDED_WORKER": "false",
    "EXTRACTOR": "rules",
    "EMBEDDING_PROVIDER": "hash",
    "GEMINI_API_KEY": "",
    "API_KEY": "",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.db import Base, get_engine, init_engine  # noqa: E402

# a developer .env must not leak into tests (empty env vars are ignored in favour of .env values)
_s = get_settings()
_s.api_key = ""
_s.gemini_api_key = ""


@pytest.fixture(autouse=True)
def clean_db():
    init_engine()
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    from app.search import index

    index._cache.update(key=None, matrix=None, meta=None)
    yield


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def tmp(tmp_path):
    return tmp_path
