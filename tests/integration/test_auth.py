from collections.abc import AsyncIterator
from datetime import timedelta

import httpx2
import pytest
from pydantic import AnyHttpUrl, SecretStr
from sqlalchemy import func, select, update

from app.core.config import Environment
from app.core.database import Database
from app.core.security import hash_token
from app.models import User, UserSession
from tests.conftest import ClientFactory

pytestmark = pytest.mark.integration

ADA = {"email": "Ada@example.org", "username": "ada", "password": "correct horse"}
SAME_ORIGIN = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
async def client(
    client_for: ClientFactory, migrated_database_url: str
) -> AsyncIterator[httpx2.AsyncClient]:
    async with client_for(migrated_database_url) as client:
        client.headers.update(SAME_ORIGIN)
        yield client


async def users(database: Database) -> list[User]:
    async for session in database.session():
        return list(await session.scalars(select(User)))
    raise AssertionError


async def session_hashes(database: Database) -> list[str]:
    async for session in database.session():
        return list(await session.scalars(select(UserSession.token_hash)))
    raise AssertionError


async def test_registration_logs_in(client: httpx2.AsyncClient, database: Database) -> None:
    response = await client.post("/register", data=ADA)

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    account = await client.get("/account")
    assert account.status_code == 200
    assert account.headers["cache-control"] == "no-store"
    assert "ada" in account.text

    [user] = await users(database)
    assert user.hashed_password is not None
    assert user.hashed_password.startswith("$argon2id$")
    assert await session_hashes(database) == [hash_token(client.cookies["session"])]


async def test_production_cookies_are_secure(
    client_for: ClientFactory, migrated_database_url: str, database: Database
) -> None:
    async with client_for(
        migrated_database_url,
        environment=Environment.PRODUCTION,
        secret_key=SecretStr("s" * 32),
        app_url=AnyHttpUrl("https://learn.example.org"),
    ) as client:
        response = await client.post("/register", data=ADA, headers=SAME_ORIGIN)
        account = await client.get("/account")

    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    assert "Secure" in cookie
    assert account.status_code == 200


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"username": "other"}, "An account with this email already exists."),
        ({"email": "other@example.org", "username": "ADA"}, "This username is taken."),
    ],
)
async def test_taken_values_are_explained(
    client: httpx2.AsyncClient, database: Database, values: dict[str, str], message: str
) -> None:
    await client.post("/register", data=ADA)
    client.cookies.clear()

    response = await client.post("/register", data=ADA | {"email": "ADA@EXAMPLE.ORG"} | values)

    assert response.status_code == 409
    assert message in response.text
    assert len(await users(database)) == 1


async def test_invalid_registration_keeps_input_but_not_the_password(
    client: httpx2.AsyncClient, database: Database
) -> None:
    form = {"email": '"><script>', "username": "ada", "password": "hunter2"}

    response = await client.post("/register", data=form)

    assert response.status_code == 422
    assert "Enter a valid email address." in response.text
    assert "Use 10 to 128 characters." in response.text
    assert 'value="ada"' in response.text
    assert "hunter2" not in response.text
    assert "<script>" not in response.text
    assert await users(database) == []


async def test_login_replaces_the_previous_session(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await client.post("/register", data=ADA)
    first_token = client.cookies["session"]

    response = await client.post(
        "/login",
        data={"email": "ada@example.org", "password": ADA["password"], "next": "/account?tab=1"},
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/account?tab=1"
    assert client.cookies["session"] != first_token
    assert await session_hashes(database) == [hash_token(client.cookies["session"])]


async def test_failed_logins_look_the_same(client: httpx2.AsyncClient, database: Database) -> None:
    await client.post("/register", data=ADA)
    client.cookies.clear()

    unknown = await client.post("/login", data={"email": "x@example.org", "password": "wrong"})
    wrong = await client.post("/login", data={"email": ADA["email"], "password": "wrong"})
    strange = await client.post("/login", data={"email": "\0", "password": "\0"})

    assert [wrong.status_code, unknown.status_code, strange.status_code] == [401] * 3
    for response in (wrong, unknown, strange):
        assert "The email or password is incorrect." in response.text
        assert "set-cookie" not in response.headers


async def test_login_does_not_redirect_to_other_sites(
    client: httpx2.AsyncClient, database: Database
) -> None:
    response = await client.post("/register", data=ADA | {"next": "https://evil.example"})

    assert response.headers["location"] == "/dashboard"


async def test_logout_ends_the_session_on_the_server(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await client.post("/register", data=ADA)
    token = client.cookies["session"]

    response = await client.post("/logout")

    assert response.status_code == 303
    assert "session" not in client.cookies
    assert await session_hashes(database) == []
    replayed = await client.get("/account", headers={"Cookie": f"session={token}"})
    assert replayed.status_code == 401


async def test_cross_site_logout_is_refused(client: httpx2.AsyncClient, database: Database) -> None:
    await client.post("/register", data=ADA)

    response = await client.post("/logout", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403
    assert (await client.get("/account")).status_code == 200


async def test_expired_sessions_and_disabled_accounts_are_refused(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await client.post("/register", data=ADA)
    async for session in database.session():
        await session.execute(
            update(UserSession).values(expires_at=func.now() - timedelta(seconds=1))
        )
        await session.commit()
    assert (await client.get("/account")).status_code == 401

    login = {"email": ADA["email"], "password": ADA["password"]}
    await client.post("/login", data=login)
    assert (await client.get("/account")).status_code == 200
    assert len(await session_hashes(database)) == 1

    async for session in database.session():
        await session.execute(update(User).values(is_active=False))
        await session.commit()
    assert (await client.get("/account")).status_code == 401
    assert (await client.post("/login", data=login)).status_code == 401


async def test_anonymous_visitors_are_sent_to_login(client: httpx2.AsyncClient) -> None:
    page = await client.get("/account?tab=1", headers={"Accept": "text/html"})
    partial = await client.get("/account", headers={"HX-Request": "true"})
    other = await client.get("/account", headers={"Cookie": "session=forged"})

    assert page.status_code == 303
    assert page.headers["location"] == "/login?next=%2Faccount%3Ftab%3D1"
    assert partial.status_code == 401
    assert partial.headers["hx-redirect"] == "/login?next=%2Fdashboard"
    assert other.status_code == 401


async def test_logged_in_users_skip_the_login_pages(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await client.post("/register", data=ADA)

    for path in ("/login", "/register"):
        assert (await client.get(path)).headers["location"] == "/dashboard"


async def test_github_is_hidden_until_configured(client: httpx2.AsyncClient) -> None:
    assert "GitHub" not in (await client.get("/login")).text
    assert (await client.post("/auth/github")).status_code == 404
    assert (await client.get("/auth/github/callback")).status_code == 404
