"""Learner history. Deleting an account removes it; deleting a lesson is blocked by it."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAt, UpdatedAt

if TYPE_CHECKING:
    from app.models.curriculum import Lesson
    from app.models.user import User


class LessonCompletion(Base):
    __tablename__ = "lesson_completions"
    __table_args__ = (UniqueConstraint("user_id", "lesson_id"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    lesson_id: Mapped[UUID] = mapped_column(
        ForeignKey("lessons.id", ondelete="RESTRICT"), index=True
    )
    completed_at: Mapped[CreatedAt]

    user: Mapped[User] = relationship(back_populates="completions", lazy="raise")
    lesson: Mapped[Lesson] = relationship(back_populates="completions", lazy="raise")


class ProjectSubmission(Base):
    """A learner's single, editable solution to a project lesson."""

    __tablename__ = "project_submissions"
    __table_args__ = (
        UniqueConstraint("user_id", "lesson_id"),
        Index(None, "lesson_id", "created_at"),
        # These become links on public pages, so other schemes such as javascript: are refused.
        CheckConstraint("repo_url GLOB 'https://*'", name="repo_url_https"),
        CheckConstraint("notebook_or_demo_url GLOB 'https://*'", name="notebook_or_demo_url_https"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    lesson_id: Mapped[UUID] = mapped_column(ForeignKey("lessons.id", ondelete="RESTRICT"))
    repo_url: Mapped[str] = mapped_column(Text)
    notebook_or_demo_url: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    user: Mapped[User] = relationship(back_populates="submissions", lazy="raise")
    lesson: Mapped[Lesson] = relationship(back_populates="submissions", lazy="raise")
