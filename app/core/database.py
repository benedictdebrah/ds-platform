"""Asynchronous SQLite engine, sessions and FastAPI dependencies.

SQLite allows one writer at a time. A transaction that reads first and writes later can fail if
another one wrote in between, so transactions that may write take the write lock when they begin.
Others wait for it, which also keeps simultaneous changes from overlapping. Reading never waits.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated, Any, cast

from fastapi import Depends, Request
from sqlalchemy import Connection, event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# How long a transaction waits for the write lock before it fails.
LOCK_TIMEOUT_SECONDS = 10
PING_TIMEOUT_SECONDS = 3
WRITING = {"begin_immediate": True}
READ_ONLY_METHODS = frozenset({"GET", "HEAD"})


def create_engine(url: str, **options: Any) -> AsyncEngine:
    """Create an engine whose connections enforce foreign keys and have real transactions."""
    engine = create_async_engine(url, connect_args={"timeout": LOCK_TIMEOUT_SECONDS}, **options)

    @event.listens_for(engine.sync_engine, "connect")
    def configure(connection: Any, _: object) -> None:
        # Otherwise the driver decides when transactions begin, and too late for savepoints.
        connection.isolation_level = None
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        # Lets pages be read while something is written.
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.close()

    @event.listens_for(engine.sync_engine, "begin")
    def begin(connection: Connection) -> None:
        immediate = connection.get_execution_options().get("begin_immediate", False)
        connection.exec_driver_sql("BEGIN IMMEDIATE" if immediate else "BEGIN")

    return engine


class Database:
    """Owns one connection pool for the lifetime of the application."""

    def __init__(self, url: str) -> None:
        self._engine = create_engine(url)
        self._reading = async_sessionmaker(self._engine, expire_on_commit=False)
        self._writing = async_sessionmaker(
            self._engine.execution_options(**WRITING), expire_on_commit=False
        )

    async def session(self, *, writing: bool = True) -> AsyncIterator[AsyncSession]:
        """Yield a session. Callers commit explicitly; uncommitted work is rolled back."""
        async with (self._writing if writing else self._reading)() as session:
            yield session

    async def ping(self) -> None:
        """Raise an exception if the database cannot answer a query promptly."""
        async with asyncio.timeout(PING_TIMEOUT_SECONDS), self._engine.connect() as connection:
            # SQLite creates missing files, so an empty database has to be noticed too.
            await connection.execute(text("SELECT 1 FROM alembic_version"))

    async def dispose(self) -> None:
        await self._engine.dispose()


async def begin_writing(session: AsyncSession) -> None:
    """Commit, then take the write lock. For the rare page view that changes something."""
    await session.commit()
    await session.connection(execution_options=WRITING)


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


DatabaseDep = Annotated[Database, Depends(get_database)]


async def get_session(request: Request, database: DatabaseDep) -> AsyncIterator[AsyncSession]:
    async for session in database.session(writing=request.method not in READ_ONLY_METHODS):
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
