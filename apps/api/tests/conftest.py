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
from northwind.generate import generate
from sqlalchemy import URL, Connection, Engine, create_engine, make_url, text
from sqlalchemy.orm import Session, sessionmaker

from factories import TEST_MAX_UPLOAD_BYTES, RecordingEnqueuer
from needtoknow.config import Settings
from needtoknow.db.session import get_session
from needtoknow.jobs import get_enqueuer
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
        # Never download a model in tests.
        embedder="fake",
    )


# TODO(phase-2): starlette deprecates its httpx-based TestClient ("install httpx2 instead").
# Since step 1b, httpx2 arrives transitively (fastembed -> huggingface-hub), so TestClient
# already uses it and the warning is gone. starlette and httpx stay pinned in uv.lock (and
# by [tool.uv] constraint-dependencies in pyproject.toml) until httpx2 is a decided choice.
@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        yield c


# --- sessions bound to the per-test transaction -----------------------------------------


@pytest.fixture(scope="session")
def northwind_out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The Northwind corpus, generated once per test session into a temp dir."""
    base = tmp_path_factory.mktemp("northwind")
    generate(out_dir=base / "out", canaries_path=base / "canaries.json")
    return base / "out"


@pytest.fixture
def session_factory(db: Connection) -> sessionmaker[Session]:
    """Sessions on the test connection. Their commits only release a savepoint, so all
    their work is still rolled back after the test."""
    return sessionmaker(bind=db, join_transaction_mode="create_savepoint", expire_on_commit=False)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as s:
        yield s


# --- API with uploads into a temp dir and a recording job queue ---------------------------


@pytest.fixture
def upload_dir(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


@pytest.fixture
def enqueuer() -> RecordingEnqueuer:
    return RecordingEnqueuer()


@pytest.fixture
def api_settings(settings: Settings, upload_dir: Path) -> Settings:
    return settings.model_copy(
        update={"upload_dir": upload_dir, "max_upload_bytes": TEST_MAX_UPLOAD_BYTES}
    )


@pytest.fixture
def api(
    api_settings: Settings,
    session_factory: sessionmaker[Session],
    enqueuer: RecordingEnqueuer,
) -> Iterator[TestClient]:
    """A client whose requests use the test transaction and never touch Redis jobs."""
    app = create_app(api_settings)

    def _session() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_enqueuer] = lambda: enqueuer
    with TestClient(app) as c:
        yield c
