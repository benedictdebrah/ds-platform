"""GitHub sign-in against a simulated GitHub. The OAuth client code is the real one."""

import base64
import hashlib
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.database import Database
from app.models import User
from app.services.github import GitHubOAuth
from tests.conftest import ClientFactory

pytestmark = pytest.mark.integration

ADA = {"email": "ada@example.org", "username": "ada", "password": "correct horse"}


class FakeGitHub:
    """Issues one code per authorization, bound to its PKCE challenge."""

    def __init__(self) -> None:
        self.user: dict[str, Any] = {"id": 42, "login": "octo-ada", "avatar_url": "https://a/1"}
        self.emails = [
            {"email": "spare@example.org", "primary": False, "verified": True},
            {"email": "octo@example.org", "primary": True, "verified": True},
        ]
        self.challenge = ""
        self.available = True

    def authorize(self, url: str) -> dict[str, str]:
        """Act as the person approving the login, and return the callback parameters."""
        query = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        assert url.startswith("https://github.com/login/oauth/authorize?")
        assert query["redirect_uri"] == "http://localhost:8000/auth/github/callback"
        assert query["code_challenge_method"] == "S256"
        self.challenge = query["code_challenge"]
        return {"code": "good-code", "state": query["state"]}

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        if not self.available:
            raise httpx2.ConnectError("offline", request=request)
        if request.url.path == "/login/oauth/access_token":
            form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if form["code"] != "good-code" or challenge != self.challenge:
                return httpx2.Response(200, json={"error": "bad_verification_code"})
            return httpx2.Response(200, json={"access_token": "token", "token_type": "bearer"})
        if request.headers.get("authorization") != "Bearer token":
            return httpx2.Response(401, json={})
        body = {"/user": self.user, "/user/emails": self.emails}[request.url.path]
        return httpx2.Response(200, json=body)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()

    def create(settings: Settings) -> GitHubOAuth:
        return GitHubOAuth(
            "client-id",
            "client-secret",
            settings.origin + "/auth/github/callback",
            transport=httpx2.MockTransport(fake.handle),
        )

    monkeypatch.setattr("app.main.create_github", create)
    return fake


@pytest.fixture
async def client(
    github: FakeGitHub, client_for: ClientFactory, migrated_database_url: str
) -> AsyncIterator[httpx2.AsyncClient]:
    async with client_for(migrated_database_url) as client:
        client.headers["Sec-Fetch-Site"] = "same-origin"
        yield client


async def log_in(
    client: httpx2.AsyncClient, github: FakeGitHub, destination: str = "/account"
) -> httpx2.Response:
    start = await client.post("/auth/github", data={"next": destination})
    assert start.status_code == 303
    params = github.authorize(start.headers["location"])
    return await client.get("/auth/github/callback", params=params)


async def users(database: Database) -> list[User]:
    async for session in database.session():
        return list(await session.scalars(select(User).order_by(User.created_at)))
    raise AssertionError


async def test_first_login_creates_an_account_and_later_ones_reuse_it(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    first = await log_in(client, github, "/account?welcome=1")

    assert first.status_code == 303
    assert first.headers["location"] == "/account?welcome=1"
    assert "github_login" not in client.cookies
    assert "octo-ada" in (await client.get("/account")).text

    client.cookies.clear()
    github.user |= {"login": "renamed", "avatar_url": "https://a/2"}
    assert (await log_in(client, github)).status_code == 303

    [user] = await users(database)
    assert (user.github_id, user.username, user.email) == (42, "octo-ada", "octo@example.org")
    assert user.email_verified_at is not None
    assert user.avatar_url == "https://a/2"
    assert user.hashed_password is None


async def test_github_only_account_has_no_password_login(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await log_in(client, github)
    client.cookies.clear()

    response = await client.post("/login", data={"email": "octo@example.org", "password": ""})

    assert response.status_code == 401


async def test_taken_username_gets_a_suffix(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await client.post("/register", data=ADA)
    client.cookies.clear()
    github.user["login"] = "ADA"

    assert (await log_in(client, github)).status_code == 303

    assert [user.username[:4] for user in await users(database)] == ["ada", "ADA-"]


async def test_matching_email_does_not_join_accounts(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await client.post("/register", data=ADA | {"email": "octo@example.org"})
    client.cookies.clear()

    response = await log_in(client, github)

    assert response.status_code == 400
    assert "Log in with its password" in response.text
    assert "session" not in client.cookies
    [user] = await users(database)
    assert user.github_id is None


async def test_logged_in_user_can_connect_github(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await client.post("/register", data=ADA)
    assert "Connect GitHub" in (await client.get("/account")).text

    assert (await log_in(client, github)).status_code == 303

    [user] = await users(database)
    assert user.github_id == 42
    assert user.email == ADA["email"]
    client.cookies.clear()
    await log_in(client, github)
    assert ADA["email"] in (await client.get("/account")).text


async def test_github_account_connects_to_one_user_only(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await log_in(client, github)
    client.cookies.clear()
    await client.post("/register", data=ADA)

    response = await log_in(client, github)

    assert response.status_code == 400
    assert "already connected to another account" in response.text
    assert [user.github_id for user in await users(database)] == [42, None]


async def test_connection_cannot_move_to_another_user(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await client.post("/register", data=ADA)
    start = await client.post("/auth/github")
    params = github.authorize(start.headers["location"])
    await client.post("/logout")
    await client.post("/register", data=ADA | {"email": "eve@example.org", "username": "eve"})

    response = await client.get("/auth/github/callback", params=params)

    assert response.status_code == 400
    assert [user.github_id for user in await users(database)] == [None, None]


@pytest.mark.parametrize(
    "change",
    [{"state": "forged"}, {"state": ""}, {"code": ""}, {"code": "stolen"}],
)
async def test_unexpected_callbacks_are_refused(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database, change: dict[str, str]
) -> None:
    start = await client.post("/auth/github")
    params = github.authorize(start.headers["location"]) | change

    response = await client.get("/auth/github/callback", params=params)

    assert response.status_code == 400
    assert "session" not in client.cookies
    assert await users(database) == []


async def test_callback_needs_the_browser_that_started(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    start = await client.post("/auth/github")
    params = github.authorize(start.headers["location"])
    cookie = client.cookies["github_login"]
    client.cookies.clear()

    missing = await client.get("/auth/github/callback", params=params)
    altered = await client.get(
        "/auth/github/callback", params=params, headers={"Cookie": f"github_login=x{cookie}"}
    )

    assert missing.status_code == altered.status_code == 400
    assert await users(database) == []


async def test_unverified_email_is_not_accepted(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    github.emails[1]["verified"] = False

    response = await log_in(client, github)

    assert response.status_code == 400
    assert "needs a verified email" in response.text
    assert await users(database) == []


async def test_disabled_account_cannot_log_in(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    await log_in(client, github)
    client.cookies.clear()
    async for session in database.session():
        await session.execute(update(User).values(is_active=False))
        await session.commit()

    response = await log_in(client, github)

    assert response.status_code == 400
    assert "disabled" in response.text


async def test_github_outage_is_explained(
    client: httpx2.AsyncClient, github: FakeGitHub, database: Database
) -> None:
    github.available = False

    response = await log_in(client, github)

    assert response.status_code == 400
    assert "GitHub could not complete the login" in response.text
