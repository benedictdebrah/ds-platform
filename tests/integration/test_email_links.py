"""Password reset and email verification, with emails caught instead of sent."""

import re
from collections.abc import AsyncIterator
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from sqlalchemy import func, select, update

from app.core.database import Database
from app.core.security import hash_token
from app.models import EmailLink, User
from app.services.mail import Mailer
from tests.conftest import ClientFactory

pytestmark = pytest.mark.integration

ADA = {"email": "Ada@example.org", "username": "ada", "password": "correct horse"}
EVE = {"email": "eve@example.org", "username": "eve", "password": "battery staple"}
NEW_PASSWORD = "a better password"


class Inbox:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def token(self, path: str) -> str:
        """Return the token in the newest email, checking where its link leads."""
        found = re.search(r"http\S+", self.messages[-1][1])
        assert found is not None
        link = urlsplit(found[0])
        assert f"{link.scheme}://{link.netloc}{link.path}" == f"http://localhost:8000{path}"
        return parse_qs(link.query)["token"][0]


@pytest.fixture
def inbox(monkeypatch: pytest.MonkeyPatch) -> Inbox:
    inbox = Inbox()

    async def send(self: Mailer, recipient: str, subject: str, text: str) -> None:
        inbox.messages.append((recipient, text))

    monkeypatch.setattr(Mailer, "send", send)
    return inbox


@pytest.fixture
async def client(
    inbox: Inbox, client_for: ClientFactory, migrated_database_url: str, database: Database
) -> AsyncIterator[httpx2.AsyncClient]:
    async with client_for(
        migrated_database_url, smtp_host="mail.example.org", email_from="school@example.org"
    ) as client:
        client.headers["Sec-Fetch-Site"] = "same-origin"
        yield client


async def get_user(database: Database, username: str = "ada") -> User:
    async for session in database.session():
        return (await session.scalars(select(User).where(User.username == username))).one()
    raise AssertionError


async def ask_for_reset(client: httpx2.AsyncClient, inbox: Inbox) -> str:
    response = await client.post("/password-reset", data={"email": "ada@example.org"})
    assert response.status_code == 200
    return inbox.token("/password-reset/new")


async def change_password(
    client: httpx2.AsyncClient, token: str, password: str = NEW_PASSWORD
) -> httpx2.Response:
    return await client.post("/password-reset/new", data={"token": token, "password": password})


async def log_in(client: httpx2.AsyncClient, password: str) -> int:
    form = {"email": ADA["email"], "password": password}
    return (await client.post("/login", data=form)).status_code


async def test_reset_changes_the_password_and_ends_every_login(
    client: httpx2.AsyncClient, inbox: Inbox, database: Database
) -> None:
    await client.post("/register", data=ADA)
    token = await ask_for_reset(client, inbox)
    page = await client.get("/password-reset/new", params={"token": token})
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"

    response = await change_password(client, token)

    assert response.headers["location"] == "/login?reset=done"
    assert (await client.get("/account")).status_code == 401
    assert "Your password was changed" in (await client.get("/login?reset=done")).text
    assert await log_in(client, ADA["password"]) == 401
    assert await log_in(client, NEW_PASSWORD) == 303
    assert (await get_user(database)).email_verified_at is not None


async def test_reset_links_work_once(client: httpx2.AsyncClient, inbox: Inbox) -> None:
    await client.post("/register", data=ADA)
    older = await ask_for_reset(client, inbox)
    token = await ask_for_reset(client, inbox)
    await change_password(client, token)

    for used in (token, older):
        assert (await change_password(client, used, "another password")).status_code == 400
        page = await client.get("/password-reset/new", params={"token": used})
        assert page.status_code == 400
        assert "This link no longer works" in page.text
    assert await log_in(client, NEW_PASSWORD) == 303


async def test_weak_password_keeps_the_link(client: httpx2.AsyncClient, inbox: Inbox) -> None:
    await client.post("/register", data=ADA)
    token = await ask_for_reset(client, inbox)

    response = await change_password(client, token, "short")

    assert response.status_code == 422
    assert "Use 10 to 128 characters." in response.text
    assert (await change_password(client, token)).status_code == 303


async def test_reset_does_not_reveal_accounts(client: httpx2.AsyncClient, inbox: Inbox) -> None:
    await client.post("/register", data=ADA)
    inbox.messages.clear()

    pages = [
        await client.post("/password-reset", data={"email": email})
        for email in ("ada@example.org", "nobody@example.org", "", "\0")
    ]

    assert {(page.status_code, page.text) for page in pages} == {(200, pages[0].text)}
    assert [recipient for recipient, _ in inbox.messages] == [ADA["email"]]


async def test_expired_links_and_disabled_accounts_are_refused(
    client: httpx2.AsyncClient, inbox: Inbox, database: Database
) -> None:
    await client.post("/register", data=ADA)
    token = await ask_for_reset(client, inbox)
    async for session in database.session():
        await session.execute(update(User).values(is_active=False))
        await session.commit()
    assert (await change_password(client, token)).status_code == 400

    async for session in database.session():
        await session.execute(update(User).values(is_active=True))
        await session.execute(update(EmailLink).values(expires_at=func.now() - timedelta(1)))
        await session.commit()
    assert (await change_password(client, token)).status_code == 400


async def test_emails_per_account_are_limited(client: httpx2.AsyncClient, inbox: Inbox) -> None:
    await client.post("/register", data=ADA)
    for _ in range(5):
        await client.post("/password-reset", data={"email": ADA["email"]})
    assert len(inbox.messages) == 1 + 3

    statuses = [(await client.post("/account/verification")).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]
    assert len(inbox.messages) == 4 + 2


async def test_registration_sends_a_verification_link(
    client: httpx2.AsyncClient, inbox: Inbox, database: Database
) -> None:
    await client.post("/register", data=ADA)
    assert "Not confirmed yet" in (await client.get("/account")).text
    token = inbox.token("/verify-email")
    async for session in database.session():
        assert await session.scalar(select(EmailLink.token_hash)) == hash_token(token)

    # Mail programs that open links must not verify anything.
    assert (await client.get("/verify-email", params={"token": token})).status_code == 200
    assert (await get_user(database)).email_verified_at is None

    response = await client.post("/verify-email", data={"token": token})
    assert response.headers["location"] == "/account"
    assert "Not confirmed yet" not in (await client.get("/account")).text
    assert (await get_user(database)).email_verified_at is not None


async def test_verification_needs_the_same_account(
    client: httpx2.AsyncClient, inbox: Inbox, database: Database
) -> None:
    await client.post("/register", data=ADA)
    token = inbox.token("/verify-email")
    client.cookies.clear()
    link = f"/verify-email?token={token}"
    anonymous = await client.get(link, headers={"Accept": "text/html"})
    assert anonymous.headers["location"].startswith("/login?next=%2Fverify-email")

    await client.post("/register", data=EVE)
    response = await client.post("/verify-email", data={"token": token})

    assert response.status_code == 400
    assert (await get_user(database, "ada")).email_verified_at is None
    assert (await get_user(database, "eve")).email_verified_at is None


async def test_links_only_work_for_their_purpose(client: httpx2.AsyncClient, inbox: Inbox) -> None:
    await client.post("/register", data=ADA)
    verification = inbox.token("/verify-email")
    reset = await ask_for_reset(client, inbox)

    assert (await change_password(client, verification)).status_code == 400
    assert (await client.post("/verify-email", data={"token": reset})).status_code == 400


async def test_mistyped_address_can_be_corrected(
    client: httpx2.AsyncClient, inbox: Inbox, database: Database
) -> None:
    await client.post("/register", data=EVE)
    client.cookies.clear()
    await client.post("/register", data=ADA | {"email": "typo@example.org"})
    old_token = inbox.token("/verify-email")

    for form, message in (
        ({"email": ADA["email"], "password": "wrong"}, "The password is incorrect."),
        ({"email": "nonsense", "password": ADA["password"]}, "Enter a valid email address."),
        ({"email": EVE["email"], "password": ADA["password"]}, "already exists"),
    ):
        response = await client.post("/account/email", data=form)
        assert response.status_code == 422
        assert message in response.text
        assert (await get_user(database)).email == "typo@example.org"

    form = {"email": ADA["email"], "password": ADA["password"]}
    assert (await client.post("/account/email", data=form)).status_code == 200
    assert inbox.messages[-1][0] == ADA["email"]
    assert (await client.post("/verify-email", data={"token": old_token})).status_code == 400
    new_token = inbox.token("/verify-email")
    assert (await client.post("/verify-email", data={"token": new_token})).status_code == 303

    # A verified address is not changed here.
    await client.post("/account/email", data=form | {"email": "other@example.org"})
    assert (await get_user(database)).email == ADA["email"]


async def test_reset_removes_github_from_an_unverified_account(
    client: httpx2.AsyncClient, inbox: Inbox, database: Database
) -> None:
    """Someone could register another person's address and connect their own GitHub account."""
    await client.post("/register", data=ADA)
    async for session in database.session():
        await session.execute(update(User).values(github_id=42))
        await session.commit()
    await change_password(client, await ask_for_reset(client, inbox))
    assert (await get_user(database)).github_id is None

    # The address is verified now, so a connection made later is the owner's.
    async for session in database.session():
        await session.execute(update(User).values(github_id=42))
        await session.commit()
    await change_password(client, await ask_for_reset(client, inbox))
    assert (await get_user(database)).github_id == 42


async def test_pages_are_hidden_without_an_email_provider(
    client_for: ClientFactory, migrated_database_url: str, database: Database
) -> None:
    async with client_for(migrated_database_url) as client:
        client.headers["Sec-Fetch-Site"] = "same-origin"
        assert "Forgot your password" not in (await client.get("/login")).text
        assert (await client.get("/password-reset")).status_code == 404
        await client.post("/register", data=ADA)
        assert "onfirm" not in (await client.get("/account")).text
        assert (await client.post("/account/verification")).status_code == 404
