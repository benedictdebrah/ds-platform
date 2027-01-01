import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings

DATABASE_URL = "sqlite+aiosqlite:///var/data/platform.db"
LONG_SECRET = "s" * 32


def load(monkeypatch: pytest.MonkeyPatch, **values: str) -> Settings:
    """Load settings the way the application does, from environment variables only."""
    defaults = {"SECRET_KEY": "short", "DATABASE_URL": DATABASE_URL}
    for name, value in (defaults | values).items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


def test_minimal_settings_use_development_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch)

    assert settings.environment is Environment.DEVELOPMENT
    assert settings.redis_url is None
    assert not settings.is_production


@pytest.mark.parametrize("missing", ["SECRET_KEY", "DATABASE_URL"])
def test_required_settings_have_no_fallback(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    with pytest.raises(ValidationError, match=missing.lower()):
        load(monkeypatch, **{missing: ""})


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://user@localhost/db",
        "sqlite:///platform.db",
        "sqlite+aiosqlite://",
        "sqlite+aiosqlite:///:memory:",
        "platform.db",
    ],
)
def test_database_must_be_an_sqlite_file(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    with pytest.raises(ValidationError, match="database_url"):
        load(monkeypatch, DATABASE_URL=url)


@pytest.mark.parametrize("url", ["http://donate.example", "javascript:alert(1)"])
def test_support_link_must_be_https(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    with pytest.raises(ValidationError, match="support_url"):
        load(monkeypatch, SUPPORT_URL=url)


def test_validation_errors_do_not_reveal_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError) as caught:
        load(monkeypatch, DATABASE_URL="postgresql://user:hunter2@localhost/db")

    assert "hunter2" not in str(caught.value)


@pytest.mark.parametrize(
    ("values", "missing"),
    [
        ({"GITHUB_CLIENT_ID": "id"}, "github_client_secret"),
        ({"STORAGE_BUCKET": "lessons"}, "storage_endpoint_url"),
        ({"WEBHOOK_SECRET": LONG_SECRET}, "curriculum_repository"),
        ({"SMTP_HOST": "mail.example.org"}, "email_from"),
        ({"SMTP_USERNAME": "school"}, "smtp_password"),
    ],
)
def test_partial_groups_are_rejected(
    monkeypatch: pytest.MonkeyPatch, values: dict[str, str], missing: str
) -> None:
    with pytest.raises(ValidationError, match=missing):
        load(monkeypatch, **values)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"APP_URL": "https://example.org"}, "secret_key"),
        ({"SECRET_KEY": LONG_SECRET, "APP_URL": "http://example.org"}, "https"),
        (
            {
                "SECRET_KEY": LONG_SECRET,
                "APP_URL": "https://example.org",
                "CURRICULUM_REPOSITORY": "example/ds-curriculum",
                "WEBHOOK_SECRET": "short",
            },
            "webhook_secret",
        ),
        (
            {
                "SECRET_KEY": LONG_SECRET,
                "APP_URL": "https://example.org",
                "SMTP_SECURITY": "none",
            },
            "smtp_security",
        ),
    ],
)
def test_unsafe_production_settings_are_rejected(
    monkeypatch: pytest.MonkeyPatch, values: dict[str, str], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        load(monkeypatch, ENVIRONMENT="production", **values)


def test_safe_production_settings_are_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(
        monkeypatch,
        ENVIRONMENT="production",
        SECRET_KEY=LONG_SECRET,
        APP_URL="https://example.org",
    )

    assert settings.is_production
