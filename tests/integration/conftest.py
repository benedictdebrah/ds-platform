"""Fixtures giving integration tests their own temporary databases."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import NullPool

from app.core.database import Database, create_engine
from app.models import Base
from tests.conftest import ClientFactory
from tests.integration.site import Site

PROJECT_ROOT = Path(__file__).parents[2]


def database_url(folder: Path) -> str:
    return f"sqlite+aiosqlite:///{(folder / 'platform.db').as_posix()}"


def alembic_config(database_url: str) -> Config:
    config = Config(PROJECT_ROOT / "alembic.ini")
    config.attributes["database_url"] = database_url
    config.attributes["configure_logging"] = False
    return config


@pytest.fixture
def empty_database_url(tmp_path: Path) -> str:
    return database_url(tmp_path)


@pytest.fixture(scope="session")
def migrated_database_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    url = database_url(tmp_path_factory.mktemp("database"))
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture
async def session(migrated_database_url: str) -> AsyncIterator[AsyncSession]:
    """Yield a session whose work, including commits, is undone after the test."""
    engine = create_engine(migrated_database_url, poolclass=NullPool)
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
