"""Database connection and per-request sessions."""

import os
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# The default matches docker-compose.yml.
DEFAULT_URL = "postgresql+psycopg://grocery:grocery@localhost:5432/grocery"

engine = create_engine(os.environ.get("DATABASE_URL", DEFAULT_URL), pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
