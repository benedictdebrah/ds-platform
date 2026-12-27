from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.database import Database
from tests.conftest import ClientFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def database(test_database_url: str) -> AsyncIterator[Database]:
    database = Database(test_database_url)
    yield database
    await database.dispose()


async def test_readiness_succeeds_with_postgresql(
    client_for: ClientFactory, test_database_url: str
) -> None:
    async with client_for(test_database_url) as client:
        response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_readiness_reports_rejected_credentials(
    client_for: ClientFactory, test_database_url: str
) -> None:
    wrong_url = make_url(test_database_url).set(password="wrong")

    async with client_for(wrong_url.render_as_string(hide_password=False)) as client:
        response = await client.get("/health/ready")

    assert response.status_code == 503


async def test_server_is_postgresql_16_or_newer(database: Database) -> None:
    async for session in database.session():
        version = await session.scalar(text("SHOW server_version_num"))

        assert version is not None
        assert int(version) >= 160000


async def test_uncommitted_work_is_rolled_back(database: Database) -> None:
    async for session in database.session():
        await session.execute(text("CREATE TABLE rollback_probe (id int)"))

    async for session in database.session():
        assert await session.scalar(text("SELECT to_regclass('rollback_probe')")) is None
