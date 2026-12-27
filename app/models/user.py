"""User accounts and login sessions."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAt

if TYPE_CHECKING:
    from app.models.progress import LessonCompletion, ProjectSubmission


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Emails and usernames are unique regardless of letter case.
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
        Index("uq_users_username_lower", text("lower(username)"), unique=True),
        CheckConstraint(
            "hashed_password IS NOT NULL OR github_id IS NOT NULL", name="has_login_method"
        ),
    )

    email: Mapped[str] = mapped_column(String(254))
    # Empty until the person has shown that they receive this address's email.
    email_verified_at: Mapped[datetime | None]
    username: Mapped[str] = mapped_column(String(50))
    hashed_password: Mapped[str | None] = mapped_column(Text)
    github_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    avatar_url: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[CreatedAt]

    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, lazy="raise"
    )
    completions: Mapped[list[LessonCompletion]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, lazy="raise"
    )
    submissions: Mapped[list[ProjectSubmission]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, lazy="raise"
    )


class UserSession(Base):
    """A revocable login. Only a hash of the cookie token is stored."""

    __tablename__ = "sessions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[CreatedAt]
    expires_at: Mapped[datetime] = mapped_column(index=True)

    user: Mapped[User] = relationship(back_populates="sessions", lazy="raise")


class LinkPurpose(StrEnum):
    RESET_PASSWORD = "reset_password"  # noqa: S105 - not a secret
    VERIFY_EMAIL = "verify_email"


class EmailLink(Base):
    """A link sent by email that works once. Only a hash of its token is stored."""

    __tablename__ = "email_links"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[LinkPurpose] = mapped_column(
        Enum(
            LinkPurpose,
            name="purpose_valid",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda purposes: [purpose.value for purpose in purposes],
        )
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # The link proves nothing about an address that the account got later.
    email: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[CreatedAt]
    expires_at: Mapped[datetime]
