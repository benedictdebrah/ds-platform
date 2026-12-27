"""Fixtures giving integration tests their own temporary databases."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.database import Database
from app.models import Base
from tests.conftest import ClientFactory
from tests.integration.site import Site

PROJECT_ROOT = Path(__file__).parents[2]


async def execute_on_server(server_url: str, statement: str) -> None:
    engine = create_async_engine(server_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.execute(text(statement))
    await engine.dispose()


@contextmanager
def temporary_database() -> Iterator[str]:
    """Create an empty database on the test server and drop it afterwards."""
    server_url = os.environ.get("TEST_DATABASE_URL")
    if not server_url:
        pytest.skip("TEST_DATABASE_URL is not set")
    name = f"ds_platform_test_{uuid4().hex}"
    asyncio.run(execute_on_server(server_url, f'CREATE DATABASE "{name}"'))
    try:
        yield make_url(server_url).set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(execute_on_server(server_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


def alembic_config(database_url: str) -> Config:
    config = Config(PROJECT_ROOT / "alembic.ini")
    config.attributes["database_url"] = database_url
    config.attributes["configure_logging"] = False
    return config


@pytest.fixture
def empty_database_url() -> Iterator[str]:
    with temporary_database() as url:
        yield url


@pytest.fixture(scope="session")
def migrated_database_url() -> Iterator[str]:
    with temporary_database() as url:
        command.upgrade(alembic_config(url), "head")
        yield url


@pytest.fixture
async def session(migrated_database_url: str) -> AsyncIterator[AsyncSession]:
    """Yield a session whose work, including commits, is undone after the test."""
    engine = create_async_engine(migrated_database_url, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        await transaction.rollback()
    await engine.dispose()


@pytest.fixture
async def database(migrated_database_url: str) -> AsyncIterator[Database]:
    """Yield a database for code that commits, and empty its tables after the test."""
    database = Database(migrated_database_url)
    yield database
    async for session in database.session():
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(table.delete())
        await session.commit()
    await database.dispose()


@pytest.fixture
def site_settings() -> dict[str, str]:
    """Override this to change the settings of the site."""
    return {}


@pytest.fixture
async def site(
    client_for: ClientFactory,
    migrated_database_url: str,
    database: Database,
    tmp_path: Path,
    site_settings: dict[str, str],
) -> AsyncIterator[Site]:
    async with client_for(
        migrated_database_url,
        content_dir=tmp_path,
        curriculum_repository="ada/lessons",
        webhook_secret="0123456789abcdef" * 4,
        **site_settings,
    ) as client:
        yield Site(client, database, tmp_path)
