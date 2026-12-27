"""Queries for showing the curriculum. Archived items are never included."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models import Course, CurriculumSync, Lesson, Path, Section, SyncStatus

ACTIVE_COURSES = Path.courses.and_(Course.archived_at.is_(None))
ACTIVE_SECTIONS = Course.sections.and_(Section.archived_at.is_(None))
ACTIVE_LESSONS = Section.lessons.and_(Lesson.archived_at.is_(None))


@dataclass(frozen=True)
class LessonView:
    lesson: Lesson
    course: Course
    path: Path
    previous: Lesson | None
    next: Lesson | None
    number: int
    total: int


async def list_paths(session: AsyncSession, *, with_lessons: bool = False) -> Sequence[Path]:
    """Return every path with its courses, starting with the default one."""
    courses = selectinload(ACTIVE_COURSES)
    if with_lessons:
        courses = courses.selectinload(ACTIVE_SECTIONS).selectinload(ACTIVE_LESSONS)
    paths = await session.scalars(
        select(Path)
        .where(Path.archived_at.is_(None))
        .order_by(Path.is_default.desc(), Path.position)
        .options(courses)
    )
    return paths.all()


async def find_path(session: AsyncSession, slug: str) -> Path | None:
    return await session.scalar(
        select(Path)
        .where(Path.slug == slug, Path.archived_at.is_(None))
        .options(
            selectinload(ACTIVE_COURSES).selectinload(ACTIVE_SECTIONS).selectinload(ACTIVE_LESSONS)
        )
    )


async def find_course(session: AsyncSession, path_slug: str, slug: str) -> Course | None:
    return await session.scalar(
        select(Course)
        .join(Course.path)
        .where(
            Path.slug == path_slug,
            Path.archived_at.is_(None),
            Course.slug == slug,
            Course.archived_at.is_(None),
        )
        .options(
            joinedload(Course.path), selectinload(ACTIVE_SECTIONS).selectinload(ACTIVE_LESSONS)
        )
    )


async def find_lesson(session: AsyncSession, slug: str) -> LessonView | None:
    """Return a lesson with its course outline and neighbours."""
    lesson = await session.scalar(
        select(Lesson)
        .where(Lesson.slug == slug, Lesson.archived_at.is_(None))
        .options(
            selectinload(Lesson.prerequisites.and_(Lesson.archived_at.is_(None))),
            joinedload(Lesson.section)
            .joinedload(Section.course)
            .options(
                joinedload(Course.path),
                selectinload(ACTIVE_SECTIONS).selectinload(ACTIVE_LESSONS),
            ),
        )
    )
    if lesson is None:
        return None
    course = lesson.section.course
    lessons = [item for section in course.sections for item in section.lessons]
    index = next(index for index, item in enumerate(lessons) if item.id == lesson.id)
    return LessonView(
        lesson=lesson,
        course=course,
        path=course.path,
        previous=lessons[index - 1] if index > 0 else None,
        next=lessons[index + 1] if index + 1 < len(lessons) else None,
        number=index + 1,
        total=len(lessons),
    )


async def find_lesson_slug_by_source(session: AsyncSession, source: str) -> str | None:
    return await session.scalar(
        select(Lesson.slug).where(Lesson.github_path == source, Lesson.archived_at.is_(None))
    )


async def find_about(session: AsyncSession) -> tuple[str, str] | None:
    """Return the location and checksum of the page about the project, if it is published."""
    record = await session.scalar(
        select(CurriculumSync)
        .where(CurriculumSync.status == SyncStatus.SUCCEEDED)
        .order_by(CurriculumSync.finished_at.desc())
        .limit(1)
    )
    if record is None or record.about_html_url is None or record.about_checksum is None:
        return None
    return record.about_html_url, record.about_checksum
