"""Alembic environment using the application's settings and asynchronous driver."""

import asyncio
from logging.config import fileConfig
from typing import Literal

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.database import WRITING, create_engine
from app.models import Base
from app.models.base import UtcDateTime

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def database_url() -> str:
    """Return the caller's URL if one was supplied, otherwise the configured database."""
    override: str | None = config.attributes.get("database_url")
    return override or Settings().database_url


def render_item(kind: str, item: object, _: object) -> str | Literal[False]:
    """Keep migrations independent of the application's own types."""
    return "sa.DateTime()" if kind == "type" and isinstance(item, UtcDateTime) else False


def run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_item=render_item,
        # SQLite can only make many changes to a table by copying it.
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_engine(database_url(), poolclass=NullPool).execution_options(**WRITING)
    try:
        async with engine.connect() as connection:
            # Copying a table drops the old one, which would delete the rows that refer to it. This
            # has no effect inside a transaction, so it has to be the driver's own statement.
            driver = (await connection.get_raw_connection()).driver_connection
            assert driver is not None  # noqa: S101
            await driver.execute("PRAGMA foreign_keys = OFF")
            # One transaction for everything, so that a failed migration changes nothing.
            async with connection.begin():
                await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


def run_offline() -> None:
    """Print SQL instead of executing it (alembic upgrade --sql)."""
    context.configure(
        url=database_url(),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
