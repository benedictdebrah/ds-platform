from app.core.config import Environment
from tests.conftest import ClientFactory

# SQLite creates missing files, but not missing folders.
UNREACHABLE_DATABASE = "sqlite+aiosqlite:////missing-folder/platform.db"


async def test_liveness_does_not_need_the_database(client_for: ClientFactory) -> None:
    async with client_for(UNREACHABLE_DATABASE) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readiness_reports_an_unreachable_database(client_for: ClientFactory) -> None:
    async with client_for(UNREACHABLE_DATABASE) as client:
        response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unavailable"}


async def test_api_is_described(client_for: ClientFactory) -> None:
    async with client_for(UNREACHABLE_DATABASE) as client:
        assert (await client.get("/docs")).status_code == 200
        paths = (await client.get("/openapi.json")).json()["paths"]

    assert set(paths) == {"/health", "/health/ready", "/webhooks/curriculum"}
    webhook = paths["/webhooks/curriculum"]["post"]
    schema = webhook["requestBody"]["content"]["application/json"]["schema"]
    assert set(schema["required"]) == {
        "repository",
        "revision",
        "sequence",
        "publication_sha256",
    }
    assert set(webhook["responses"]) == {"200", "401", "403", "413", "422", "503"}


async def test_production_has_no_pages_with_outside_scripts(client_for: ClientFactory) -> None:
    settings = {
        "environment": Environment.PRODUCTION,
        "secret_key": "s" * 32,
        "app_url": "https://learn.example",
    }
    async with client_for(UNREACHABLE_DATABASE, **settings) as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/redoc")).status_code == 404
