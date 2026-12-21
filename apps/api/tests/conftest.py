"""Test fixtures.

Tests run against a dedicated database (default: needtoknow_test) on the same server as
DATABASE_URL. It is dropped, recreated and migrated once per session. The dev database is
never touched: any target whose name does not end in "_test" is refused.
"""

import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import URL, Connection, Engine, create_engine, make_url, text

from needtoknow.config import Settings
from needtoknow.main import create_app

API_DIR = Path(__file__).resolve().parents[1]
TEST_DB_NAME = os.environ.get("TEST_DATABASE_NAME", "needtoknow_test")
_SAFE_TEST_DB = re.compile(r"^[a-z0-9_]+_test$")


def _test_database_url() -> URL:
    if not _SAFE_TEST_DB.fullmatch(TEST_DB_NAME):
        raise RuntimeError(f"Refusing to use {TEST_DB_NAME!r}: test DB names must end in _test")
    return make_url(Settings().database_url).set(database=TEST_DB_NAME)


def _alembic_config(url: URL) -> Config:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    # ConfigParser interpolation: escape % in passwords.
    cfg.set_main_option(
        "sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%")
    )
    return cfg


@pytest.fixture(scope="session")
def test_db_url() -> Iterator[URL]:
    url = _test_database_url()
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    command.upgrade(_alembic_config(url), "head")
    yield url
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture(scope="session")
def alembic_config(test_db_url: URL) -> Config:
    return _alembic_config(test_db_url)


@pytest.fixture(scope="session")
def engine(test_db_url: URL) -> Iterator[Engine]:
    eng = create_engine(test_db_url)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Connection]:
    """A connection whose work is rolled back after each test."""
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            yield conn
        finally:
            trans.rollback()


@pytest.fixture(scope="session")
def settings(test_db_url: URL) -> Settings:
    return Settings(
        app_env="test",
        database_url=test_db_url.render_as_string(hide_password=False),
    )


# TODO(phase-1b): starlette deprecates its httpx-based TestClient ("install httpx2 instead").
# The warning is left on purpose; starlette and httpx are pinned in uv.lock (and by
# [tool.uv] constraint-dependencies in pyproject.toml) until we decide on httpx2.
@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        yield c
