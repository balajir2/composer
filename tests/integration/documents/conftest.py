"""Reuse the real-Postgres execution fixtures for Documents tests."""

from tests.integration.db.conftest import engine, session
from tests.integration.sqla_phase4a.conftest import (
    admin,
    app,
    db,
    exec_api,
    make_user,
    member,
    phase4a_env,
    sessionmaker_,
)

__all__ = [
    "admin",
    "app",
    "db",
    "engine",
    "exec_api",
    "make_user",
    "member",
    "phase4a_env",
    "session",
    "sessionmaker_",
]
