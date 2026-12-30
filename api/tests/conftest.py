"""Tests run on real PostgreSQL, because duplicate handling relies on it.

By default a temporary server is started and deleted afterwards. To use your
own, set TEST_DATABASE_URL. Its tables are EMPTIED before every test, which is
why DATABASE_URL is never used here.
"""

import os
import tempfile

import pytest

url = os.environ.get("TEST_DATABASE_URL")
if not url:
    import pgserver

    server = pgserver.get_server(tempfile.mkdtemp(prefix="gs-test-"), cleanup_mode="delete")
    url = server.get_uri().replace("postgresql://", "postgresql+psycopg://")
os.environ["DATABASE_URL"] = url

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def close_connections():
    yield
    engine.dispose()


@pytest.fixture
def client():
    Base.metadata.create_all(engine)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.exec_driver_sql(f"TRUNCATE {tables} RESTART IDENTITY")
    with SessionLocal() as session:
        seed(session)
    with TestClient(app) as test_client:
        yield test_client
