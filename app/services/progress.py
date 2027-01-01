"""Learner progress and project submissions. Callers commit.

Progress counts only lessons that are currently published. Completions of archived lessons are kept,
and count again if the lesson returns.
"""

from collections.abc import Iterable, Sequence, Set
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import Course, Lesson, LessonCompletion, Path, ProjectSubmission, User
from app.models.base import utc_now
from app.schemas.progress import Submission

SOLUTIONS_PER_PAGE = 50


@dataclass(frozen=True)
class Progress:
    completed: int
    total: int

    @property
    def percent(self) -> int:
        """Rounded down, so that 100 always means finished."""
        return self.completed * 100 // self.total if self.total else 0

    @property
    def is_complete(self) -> bool:
        return self.total > 0 and self.completed == self.total


@dataclass(frozen=True)
class PathProgress:
    path: Path
    overall: Progress
    courses: dict[UUID, Progress]
    next_lesson: Lesson | None


def lessons_in(course: Course) -> list[Lesson]:
    return [lesson for section in course.sections for lesson in section.lessons]


def measure(lessons: Iterable[Lesson], completed: Set[UUID]) -> Progress:
    done = [lesson.id in completed for lesson in lessons]
    return Progress(completed=sum(done), total=len(done))


def measure_path(path: Path, completed: Set[UUID]) -> PathProgress:
    lessons = [lesson for course in path.courses for lesson in lessons_in(course)]
    return PathProgress(
        path=path,
        overall=measure(lessons, completed),
        courses={course.id: measure(lessons_in(course), completed) for course in path.courses},
        next_lesson=next((lesson for lesson in lessons if lesson.id not in completed), None),
    )


async def completed_lessons(session: AsyncSession, user: User) -> set[UUID]:
    """Return the ids of every lesson the user has completed."""
    ids = await session.scalars(
        select(LessonCompletion.lesson_id).where(LessonCompletion.user_id == user.id)
    )
    return set(ids)


async def course_context(
    session: AsyncSession, user: User | None, course: Course
) -> dict[str, Any]:
    """Return what pages about a course show. Visitors without an account have no progress."""
    if user is None:
        return {"completed": set(), "course_progress": None}
    completed = await completed_lessons(session, user)
    return {
        "completed": completed,
        "course_progress": measure(lessons_in(course), completed),
    }


async def set_completion(
    session: AsyncSession, user: User, lesson: Lesson, *, completed: bool
) -> None:
    """Record whether a lesson is complete. Repeating a request changes nothing."""
    if completed:
        await session.execute(
            insert(LessonCompletion)
            .values(user_id=user.id, lesson_id=lesson.id)
            .on_conflict_do_nothing(index_elements=["user_id", "lesson_id"])
        )
    else:
        await session.execute(
            delete(LessonCompletion).where(
                LessonCompletion.user_id == user.id, LessonCompletion.lesson_id == lesson.id
            )
        )


async def find_submission(
    session: AsyncSession, user: User, lesson: Lesson
) -> ProjectSubmission | None:
    return await session.scalar(
        select(ProjectSubmission).where(
            ProjectSubmission.user_id == user.id, ProjectSubmission.lesson_id == lesson.id
        )
    )


async def save_submission(
    session: AsyncSession, user: User, lesson: Lesson, submission: Submission
) -> None:
    """Create the user's submission for a project, or replace its details."""
    demo = submission.notebook_or_demo_url
    details = {
        "repo_url": str(submission.repo_url),
        "notebook_or_demo_url": str(demo) if demo else None,
        "is_public": submission.is_public,
    }
    await session.execute(
        insert(ProjectSubmission)
        .values(user_id=user.id, lesson_id=lesson.id, **details)
        .on_conflict_do_update(
            index_elements=["user_id", "lesson_id"], set_={**details, "updated_at": utc_now()}
        )
    )


async def list_submissions(session: AsyncSession, user: User) -> Sequence[ProjectSubmission]:
    """Return the user's submissions, including those for archived projects."""
    submissions = await session.scalars(
        select(ProjectSubmission)
        .where(ProjectSubmission.user_id == user.id)
        .order_by(ProjectSubmission.created_at.desc(), ProjectSubmission.id)
        .options(joinedload(ProjectSubmission.lesson))
    )
    return submissions.all()


async def list_public_solutions(
    session: AsyncSession, lesson: Lesson, page: int
) -> tuple[Sequence[ProjectSubmission], bool]:
    """Return one page of shared solutions, newest first, and whether more follow."""
    submissions = await session.scalars(
        select(ProjectSubmission)
        .join(ProjectSubmission.user)
        .where(
            ProjectSubmission.lesson_id == lesson.id,
            ProjectSubmission.is_public,
            User.is_active,
        )
        .order_by(ProjectSubmission.created_at.desc(), ProjectSubmission.id)
        .offset((page - 1) * SOLUTIONS_PER_PAGE)
        .limit(SOLUTIONS_PER_PAGE + 1)
        .options(joinedload(ProjectSubmission.user))
    )
    found = submissions.all()
    return found[:SOLUTIONS_PER_PAGE], len(found) > SOLUTIONS_PER_PAGE
