"""Curriculum structure, mirrored from the manifest in the curriculum repository.

Each item is identified by its permanent manifest ``key``. Titles, slugs, positions and parents
may change freely. Items removed from the manifest are archived, not deleted, and foreign keys
restrict deletion so that learner history cannot be lost by accident.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Enum,
    ForeignKey,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAt

if TYPE_CHECKING:
    from app.models.progress import LessonCompletion, ProjectSubmission

ACTIVE = text("archived_at IS NULL")


class CurriculumItem:
    """Columns shared by every level of the curriculum."""

    key: Mapped[str] = mapped_column(String(200), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int]
    archived_at: Mapped[datetime | None]


class Path(CurriculumItem, Base):
    __tablename__ = "paths"
    __table_args__ = (
        # Archived items release their slug for reuse.
        Index("uq_paths_slug_active", "slug", unique=True, postgresql_where=ACTIVE),
        Index(
            "uq_paths_default_active",
            "is_default",
            unique=True,
            postgresql_where=text("is_default AND archived_at IS NULL"),
        ),
        CheckConstraint("position >= 0", name="position_not_negative"),
    )

    slug: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_default: Mapped[bool] = mapped_column(default=False, server_default=false())

    courses: Mapped[list[Course]] = relationship(
        back_populates="path", order_by="Course.position", passive_deletes="all", lazy="raise"
    )


class Course(CurriculumItem, Base):
    __tablename__ = "courses"
    __table_args__ = (
        Index(
            "uq_courses_path_slug_active", "path_id", "slug", unique=True, postgresql_where=ACTIVE
        ),
        Index(None, "path_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
    )

    path_id: Mapped[UUID] = mapped_column(ForeignKey("paths.id", ondelete="RESTRICT"))
    slug: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")

    path: Mapped[Path] = relationship(back_populates="courses", lazy="raise")
    sections: Mapped[list[Section]] = relationship(
        back_populates="course", order_by="Section.position", passive_deletes="all", lazy="raise"
    )


class Section(CurriculumItem, Base):
    __tablename__ = "sections"
    __table_args__ = (
        Index(None, "course_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
    )

    course_id: Mapped[UUID] = mapped_column(ForeignKey("courses.id", ondelete="RESTRICT"))

    course: Mapped[Course] = relationship(back_populates="sections", lazy="raise")
    lessons: Mapped[list[Lesson]] = relationship(
        back_populates="section", order_by="Lesson.position", passive_deletes="all", lazy="raise"
    )


lesson_prerequisites = Table(
    "lesson_prerequisites",
    Base.metadata,
    Column("lesson_id", ForeignKey("lessons.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "prerequisite_id",
        ForeignKey("lessons.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
    CheckConstraint("lesson_id <> prerequisite_id", name="not_own_prerequisite"),
)


class Lesson(CurriculumItem, Base):
    __tablename__ = "lessons"
    __table_args__ = (
        # Unique across the platform, so a lesson keeps its URL when it moves between sections.
        Index("uq_lessons_slug_active", "slug", unique=True, postgresql_where=ACTIVE),
        Index(None, "section_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
        CheckConstraint("estimated_minutes > 0", name="estimated_minutes_positive"),
    )

    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id", ondelete="RESTRICT"))
    slug: Mapped[str] = mapped_column(String(200))
    github_path: Mapped[str] = mapped_column(Text)
    rendered_html_url: Mapped[str | None] = mapped_column(Text)
    content_checksum: Mapped[str | None] = mapped_column(String(64))
    colab_url: Mapped[str | None] = mapped_column(Text)
    is_project: Mapped[bool] = mapped_column(default=False, server_default=false())
    learning_objectives: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'")
    )
    estimated_minutes: Mapped[int | None]
    # When the lesson's content last changed. Set by synchronization.
    updated_at: Mapped[CreatedAt]

    section: Mapped[Section] = relationship(back_populates="lessons", lazy="raise")
    prerequisites: Mapped[list[Lesson]] = relationship(
        secondary=lesson_prerequisites,
        primaryjoin=lambda: Lesson.id == lesson_prerequisites.c.lesson_id,
        secondaryjoin=lambda: Lesson.id == lesson_prerequisites.c.prerequisite_id,
        lazy="raise",
    )
    completions: Mapped[list[LessonCompletion]] = relationship(
        back_populates="lesson", passive_deletes="all", lazy="raise"
    )
    submissions: Mapped[list[ProjectSubmission]] = relationship(
        back_populates="lesson", passive_deletes="all", lazy="raise"
    )


class SyncStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class CurriculumSync(Base):
    """One published curriculum revision and the outcome of applying it."""

    __tablename__ = "curriculum_syncs"
    __table_args__ = (
        UniqueConstraint("repository", "revision"),
        Index(None, "repository", "sequence"),
    )

    repository: Mapped[str] = mapped_column(String(200))
    revision: Mapped[str] = mapped_column(String(64))
    # Increases with every publication, so late deliveries of older revisions can be ignored.
    sequence: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[SyncStatus] = mapped_column(
        Enum(
            SyncStatus,
            name="status_valid",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda statuses: [status.value for status in statuses],
        )
    )
    error: Mapped[str | None] = mapped_column(Text)
    # The page about the project, which is not part of any path.
    about_html_url: Mapped[str | None] = mapped_column(Text)
    about_checksum: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[CreatedAt]
    finished_at: Mapped[datetime | None]
