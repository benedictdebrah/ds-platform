import asyncio

import pytest
from alembic import command
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.models import Base
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration


def table_names(database_url: str) -> set[str]:
    async def read() -> set[str]:
        engine = create_async_engine(database_url, poolclass=NullPool)
        async with engine.connect() as connection:
            names = await connection.run_sync(lambda sync: inspect(sync).get_table_names())
        await engine.dispose()
        return set(names)

    return asyncio.run(read())


def test_migrations_apply_and_reverse(empty_database_url: str) -> None:
    config = alembic_config(empty_database_url)
    expected = set(Base.metadata.tables) | {"alembic_version"}

    command.upgrade(config, "head")
    assert table_names(empty_database_url) == expected

    command.downgrade(config, "base")
    assert table_names(empty_database_url) == {"alembic_version"}

    command.upgrade(config, "head")
    assert table_names(empty_database_url) == expected


def test_migrations_match_the_models(migrated_database_url: str) -> None:
    # Raises if autogenerate would produce any change.
    command.check(alembic_config(migrated_database_url))
