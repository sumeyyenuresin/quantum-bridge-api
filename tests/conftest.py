import os

import pytest

# Use a throwaway database unless the CI job points us at PostgreSQL.
os.environ.setdefault("QBAPI_DATABASE_URL", "sqlite:///./test_qbridge_api.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:
        yield c
