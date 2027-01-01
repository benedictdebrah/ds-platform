"""Application settings, read from environment variables and an optional .env file."""

from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import (
    AnyHttpUrl,
    EmailStr,
    RedisDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

MIN_PRODUCTION_SECRET_LENGTH = 32


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class SmtpSecurity(StrEnum):
    STARTTLS = "starttls"
    TLS = "tls"
    NONE = "none"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        # Validation errors must not echo secrets into logs.
        hide_input_in_errors=True,
    )

    environment: Environment = Environment.DEVELOPMENT
    app_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8000")
    secret_key: SecretStr
    database_url: str

    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None

    # Without these, password reset and email verification are hidden.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_security: SmtpSecurity = SmtpSecurity.STARTTLS
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    email_from: EmailStr | None = None

    # Where people can give money. Without it, the support page is hidden.
    support_url: AnyHttpUrl | None = None

    # The only repository whose signed publishing notices are accepted.
    curriculum_repository: str | None = None
    webhook_secret: SecretStr | None = None

    content_dir: Path = Path("var/content")
    # Files built by scripts/build_assets.py.
    static_dir: Path = Path("var/static")

    storage_endpoint_url: AnyHttpUrl | None = None
    storage_access_key_id: str | None = None
    storage_secret_access_key: SecretStr | None = None
    storage_bucket: str | None = None
    storage_region: str = "auto"

    redis_url: RedisDsn | None = None

    @property
    def is_production(self) -> bool:
        return self.environment is Environment.PRODUCTION

    @property
    def origin(self) -> str:
        """The site's origin, written as browsers send it."""
        url = self.app_url
        default_port = 443 if url.scheme == "https" else 80
        port = "" if url.port in (None, default_port) else f":{url.port}"
        return f"{url.scheme}://{url.host}{port}"

    @field_validator("database_url")
    @classmethod
    def require_sqlite_file(cls, value: str) -> str:
        try:
            url = make_url(value)
        except ArgumentError:
            url = None
        if url is None or url.drivername != "sqlite+aiosqlite" or not url.database:
            raise ValueError("must be sqlite+aiosqlite:/// followed by the path of a file")
        if url.database == ":memory:":
            raise ValueError("must name a file, because each connection would get its own memory")
        return value

    @field_validator("support_url")
    @classmethod
    def require_https(cls, value: AnyHttpUrl | None) -> AnyHttpUrl | None:
        if value is not None and value.scheme != "https":
            raise ValueError("must start with https://")
        return value

    @model_validator(mode="after")
    def require_complete_groups(self) -> Self:
        groups = (
            ("github_client_id", "github_client_secret"),
            ("curriculum_repository", "webhook_secret"),
            ("smtp_host", "email_from"),
            ("smtp_username", "smtp_password"),
            (
                "storage_endpoint_url",
                "storage_access_key_id",
                "storage_secret_access_key",
                "storage_bucket",
            ),
        )
        for names in groups:
            missing = [name for name in names if getattr(self, name) is None]
            if missing and len(missing) < len(names):
                raise ValueError(f"incomplete configuration, also set: {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def require_safe_production_values(self) -> Self:
        if not self.is_production:
            return self
        for name in ("secret_key", "webhook_secret"):
            secret: SecretStr | None = getattr(self, name)
            if secret is not None and len(secret.get_secret_value()) < MIN_PRODUCTION_SECRET_LENGTH:
                raise ValueError(
                    f"{name} needs at least {MIN_PRODUCTION_SECRET_LENGTH} characters in production"
                )
        if self.app_url.scheme != "https":
            raise ValueError("app_url must use https in production")
        if self.smtp_security is SmtpSecurity.NONE:
            raise ValueError("smtp_security cannot be none in production")
        return self
