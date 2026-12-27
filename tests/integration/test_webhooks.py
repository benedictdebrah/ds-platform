from collections.abc import AsyncIterator
from pathlib import Path as FilePath

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.database import Database
from app.core.security import sign_webhook
from app.models import CurriculumSync, Lesson
from tests.conftest import ClientFactory
from tests.publishing import REPOSITORY, publish, sample_manifest

pytestmark = pytest.mark.integration

URL = "/webhooks/curriculum"
SECRET = "webhook-secret"


@pytest.fixture
async def client(
    client_for: ClientFactory, migrated_database_url: str, tmp_path: FilePath
) -> AsyncIterator[httpx2.AsyncClient]:
    settings = {
        "curriculum_repository": REPOSITORY,
        "webhook_secret": SecretStr(SECRET),
        "content_dir": tmp_path,
    }
    async with client_for(migrated_database_url, **settings) as client:
        yield client


async def send(client: httpx2.AsyncClient, body: bytes, secret: str = SECRET) -> httpx2.Response:
    headers = {"X-Hub-Signature-256": sign_webhook(secret, body)}
    return await client.post(URL, content=body, headers=headers)


async def count(database: Database, model: type[Lesson | CurriculumSync]) -> int:
    async for session in database.session():
        return await session.scalar(select(func.count()).select_from(model)) or 0
    raise AssertionError


async def test_signed_notice_is_applied_and_repeatable(
    client: httpx2.AsyncClient, database: Database, tmp_path: FilePath
) -> None:
    body = publish(tmp_path, sample_manifest(), 1).model_dump_json().encode()

    first = await send(client, body)
    second = await send(client, body)

    assert first.status_code == second.status_code == 200
    assert first.json() == {"outcome": "applied", "created": 9, "updated": 0, "archived": 0}
    assert second.json()["outcome"] == "already_applied"
    assert await count(database, Lesson) == 4


async def test_unsigned_and_wrongly_signed_notices_are_rejected(
    client: httpx2.AsyncClient, database: Database, tmp_path: FilePath
) -> None:
    body = publish(tmp_path, sample_manifest(), 1).model_dump_json().encode()

    unsigned = await client.post(URL, content=body)
    wrong_secret = await send(client, body, secret="guess")
    altered = await client.post(
        URL, content=body + b" ", headers={"X-Hub-Signature-256": sign_webhook(SECRET, body)}
    )

    assert [unsigned.status_code, wrong_secret.status_code, altered.status_code] == [401] * 3
    assert await count(database, Lesson) == 0
    assert await count(database, CurriculumSync) == 0


async def test_signature_is_checked_before_the_payload(client: httpx2.AsyncClient) -> None:
    assert (await send(client, b"not json", secret="guess")).status_code == 401
    assert (await send(client, b"not json")).status_code == 422
    assert (await send(client, b"{}")).status_code == 422


async def test_other_repositories_cannot_publish(
    client: httpx2.AsyncClient, database: Database, tmp_path: FilePath
) -> None:
    notice = publish(tmp_path, sample_manifest(), 1)
    body = notice.model_copy(update={"repository": "example/fork"}).model_dump_json().encode()

    assert (await send(client, body)).status_code == 403
    assert await count(database, CurriculumSync) == 0


async def test_unusable_revision_is_explained(
    client: httpx2.AsyncClient, database: Database, tmp_path: FilePath
) -> None:
    manifest = sample_manifest()
    manifest["paths"][0]["slug"] = "Not A Slug"

    response = await send(client, publish(tmp_path, manifest, 1).model_dump_json().encode())

    assert response.status_code == 422
    assert "paths.0.slug" in response.json()["detail"]
    assert await count(database, Lesson) == 0


async def test_oversized_payload_is_refused(client: httpx2.AsyncClient) -> None:
    assert (await send(client, b" " * 20_000)).status_code == 413


async def test_publishing_is_off_until_configured(
    client_for: ClientFactory, migrated_database_url: str
) -> None:
    async with client_for(migrated_database_url) as client:
        assert (await send(client, b"{}")).status_code == 503
