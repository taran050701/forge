from __future__ import annotations

import os
from pathlib import Path
import sys

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TEST_DB_URL = os.environ.get("FORGE_TEST_DATABASE_URL") or os.environ.get("FORGE_DATABASE_URL")

if not TEST_DB_URL:
    raise RuntimeError(
        "Set FORGE_TEST_DATABASE_URL (preferred) or FORGE_DATABASE_URL before running tests."
    )

os.environ["FORGE_DATABASE_URL"] = TEST_DB_URL

from forge.config import get_settings  # noqa: E402

get_settings.cache_clear()

test_engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
TestSessionMaker = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)

from forge.orchestrator.app import create_app  # noqa: E402
from forge.orchestrator.deps import get_session  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def apply_migrations() -> None:
    root = Path(__file__).resolve().parents[1]
    alembic_ini = root / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
async def dispose_engine() -> None:
    yield
    await test_engine.dispose()


@pytest.fixture(autouse=True)
async def clean_db() -> None:
    async with test_engine.begin() as conn:
        await conn.execute(text("TRUNCATE attempts, runs, jobs RESTART IDENTITY CASCADE"))


@pytest.fixture
async def db_session():
    async with TestSessionMaker() as session:
        yield session


@pytest.fixture
async def client():
    from httpx import ASGITransport, AsyncClient

    app = create_app()

    async def _override_session():
        async with TestSessionMaker() as session:
            yield session

    app.dependency_overrides[get_session] = _override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
