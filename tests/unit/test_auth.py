import pytest
from pydantic import ValidationError

from app.core.auth import DEFAULT_DESTINATION, safe_destination
from app.core.security import hash_password, verify_password
from app.schemas.auth import FIELD_MESSAGES, Registration
from app.schemas.forms import field_errors
from tests.conftest import ClientFactory

# These requests must be decided before the database is needed.
NO_DATABASE = "postgresql+asyncpg://user:secret@127.0.0.1:1/db"


async def test_passwords_are_hashed_with_argon2() -> None:
    hashed = await hash_password("correct horse")

    assert hashed.startswith("$argon2id$")
    assert await verify_password("correct horse", hashed) == (True, None)
    assert (await verify_password("wrong horse", hashed))[0] is False
    assert (await verify_password("anything", None))[0] is False


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"email": "not-an-email"}, "email"),
        ({"username": "ab"}, "username"),
        ({"username": "a" * 40}, "username"),
        ({"username": "<script>"}, "username"),
        ({"username": "-ada"}, "username"),
        ({"password": "too short"}, "password"),
        ({"password": "x" * 129}, "password"),
    ],
)
def test_invalid_registrations_are_explained(values: dict[str, str], field: str) -> None:
    valid = {"email": "ada@example.org", "username": "ada", "password": "correct horse"}

    with pytest.raises(ValidationError) as caught:
        Registration(**(valid | values))

    assert list(field_errors(caught.value, FIELD_MESSAGES)) == [field]


@pytest.mark.parametrize("path", ["/", "/lessons/mean", "/search?q=a&page=2"])
def test_local_destinations_are_kept(path: str) -> None:
    assert safe_destination(path) == path


@pytest.mark.parametrize(
    "destination",
    [
        "",
        "https://evil.example",
        "//evil.example",
        "/\\evil.example",
        "\\\\evil.example",
        "/\t/evil.example",
        "/\n/evil.example",
        "javascript:alert(1)",
        "account",
    ],
)
def test_other_destinations_are_replaced(destination: str) -> None:
    assert safe_destination(destination) == DEFAULT_DESTINATION


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        ({"Sec-Fetch-Site": "same-origin"}, True),
        ({"Origin": "http://localhost:8000"}, True),
        ({}, False),
        ({"Origin": "https://evil.example"}, False),
        ({"Origin": "null"}, False),
        ({"Sec-Fetch-Site": "cross-site"}, False),
        ({"Sec-Fetch-Site": "same-site"}, False),
        ({"Sec-Fetch-Site": "none"}, False),
        ({"Sec-Fetch-Site": "cross-site", "Origin": "http://localhost:8000"}, False),
    ],
)
async def test_cross_site_requests_are_refused(
    client_for: ClientFactory, headers: dict[str, str], allowed: bool
) -> None:
    async with client_for(NO_DATABASE) as client:
        response = await client.post("/logout", headers=headers)

    assert response.status_code == (303 if allowed else 403)
