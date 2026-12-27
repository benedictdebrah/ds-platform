import os
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, Protocol

import httpx2
import pytest
from pydantic import PostgresDsn, SecretStr

from app.core.config import Environment, Settings
from app.main import create_app


class ClientFactory(Protocol):
    def __call__(
        self, database_url: str, **settings: Any
    ) -> AbstractAsyncContextManager[httpx2.AsyncClient]: ...


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's exported variables from changing test results."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture
def client_for() -> ClientFactory:
    """Build a client for an application using the given database, running its lifespan."""

    @asynccontextmanager
    async def build(database_url: str, **settings: Any) -> AsyncIterator[httpx2.AsyncClient]:
        defaults: dict[str, Any] = {
            "environment": Environment.TEST,
            "secret_key": SecretStr("test-secret"),
            "database_url": PostgresDsn(database_url),
        }
        app_settings = Settings(_env_file=None, **(defaults | settings))
        app = create_app(app_settings)
        transport = httpx2.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=transport, base_url=app_settings.origin) as client,
        ):
            yield client

    return build


@pytest.fixture
def test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    return url
