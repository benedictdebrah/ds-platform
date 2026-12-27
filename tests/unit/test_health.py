from tests.conftest import ClientFactory

# Port 1 is reserved, so connections are refused.
UNREACHABLE_DATABASE = "postgresql+asyncpg://user:hunter2@127.0.0.1:1/db"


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
