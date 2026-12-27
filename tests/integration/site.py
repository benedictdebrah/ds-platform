"""A running application with a curriculum, used the way a browser uses it."""

from pathlib import Path
from typing import Any

import httpx2

from app.core.database import Database
from app.services.storage import LocalStorage
from app.services.sync_service import synchronize
from tests.publishing import publish

BROWSER = {"Accept": "text/html", "Sec-Fetch-Site": "same-origin"}
HTMX = {"HX-Request": "true"}


class Site:
    def __init__(self, client: httpx2.AsyncClient, database: Database, root: Path) -> None:
        self.client = client
        self.database = database
        self.root = root

    async def publish(self, manifest: dict[str, Any], sequence: int = 1, **options: Any) -> Path:
        """Publish a revision and return its folder."""
        notice = publish(self.root, manifest, sequence, **options)
        async for session in self.database.session():
            await synchronize(session, LocalStorage(self.root), notice)
        return self.root / "revisions" / notice.revision

    async def get(self, url: str, **headers: str) -> httpx2.Response:
        return await self.client.get(url, headers=BROWSER | headers)

    async def post(
        self, url: str, data: dict[str, str], headers: dict[str, str] | None = None
    ) -> httpx2.Response:
        return await self.client.post(url, data=data, headers=BROWSER | (headers or {}))

    async def log_in_as(self, username: str) -> None:
        """Log in as a learner in place of the current one, creating the account if needed."""
        self.client.cookies.clear()
        form = {
            "email": f"{username}@example.org",
            "username": username,
            "password": "a long password",
        }
        response = await self.post("/register", form)
        if response.status_code == 409:
            response = await self.post("/login", form)
        assert response.status_code == 303
