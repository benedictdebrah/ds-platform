import asyncio

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.core.database import Database, begin_writing
from app.models import User
from tests.conftest import ClientFactory

pytestmark = pytest.mark.integration


def make_user(name: str) -> User:
    return User(email=f"{name}@example.org", username=name, hashed_password="hash")


async def count_users(database: Database) -> int | None:
    async for session in database.session(writing=False):
        return await session.scalar(select(func.count()).select_from(User))
    return None


async def test_readiness_succeeds_with_a_migrated_database(
    client_for: ClientFactory, migrated_database_url: str
) -> None:
    async with client_for(migrated_database_url) as client:
        response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_readiness_reports_missing_migrations(
    client_for: ClientFactory, empty_database_url: str
) -> None:
    async with client_for(empty_database_url) as client:
        response = await client.get("/health/ready")

    assert response.status_code == 503


async def test_connections_enforce_foreign_keys(database: Database) -> None:
    async for session in database.session():
        assert await session.scalar(text("PRAGMA foreign_keys")) == 1
        assert await session.scalar(text("PRAGMA journal_mode")) == "wal"


async def test_uncommitted_work_is_rolled_back(database: Database) -> None:
    async for session in database.session():
        session.add(make_user("ada"))
        await session.flush()

    assert await count_users(database) == 0


async def test_writers_wait_for_each_other_and_readers_do_not(database: Database) -> None:
    async def add_after_reading(name: str) -> None:
        async for session in database.session():
            await session.scalar(select(func.count()).select_from(User))
            await asyncio.sleep(0.02)
            session.add(make_user(name))
            await session.commit()

    async for session in database.session():
        session.add(make_user("ada"))
        await session.flush()
        waiting = [asyncio.create_task(add_after_reading(f"user-{n}")) for n in range(5)]
        assert await asyncio.wait_for(count_users(database), timeout=2) == 0
        assert not any(task.done() for task in waiting)
        await session.commit()
    await asyncio.gather(*waiting)

    assert await count_users(database) == 6


async def test_page_view_can_start_writing(database: Database) -> None:
    async for reader in database.session(writing=False):
        await reader.scalar(select(func.count()).select_from(User))
        # Written in between, which would make a plain change from reading to writing fail.
        async for writer in database.session():
            writer.add(make_user("ada"))
            await writer.commit()

        await begin_writing(reader)
        reader.add(make_user("grace"))
        await reader.commit()

    assert await count_users(database) == 2


async def test_locked_database_is_an_error(
    database: Database, monkeypatch: pytest.MonkeyPatch, migrated_database_url: str
) -> None:
    monkeypatch.setattr("app.core.database.LOCK_TIMEOUT_SECONDS", 0.05)
    impatient = Database(migrated_database_url)
    async for session in database.session():
        await session.connection()
        async for other in impatient.session():
            with pytest.raises(OperationalError, match="locked"):
                await other.connection()
    await impatient.dispose()
