from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    Base,
    Course,
    CurriculumSync,
    Lesson,
    LessonCompletion,
    Path,
    ProjectSubmission,
    Section,
    SyncStatus,
    User,
    UserSession,
)

pytestmark = pytest.mark.integration

REPO_URL = "https://github.com/learner/project"


def make_user(name: str = "ada") -> User:
    return User(email=f"{name}@example.org", username=name, hashed_password="hash")


def make_lesson(section: Section, name: str, **values: object) -> Lesson:
    defaults = {
        "key": name,
        "slug": name,
        "title": name,
        "position": 0,
        "github_path": f"paths/{name}.qmd",
    }
    return Lesson(section_id=section.id, **(defaults | values))


@pytest.fixture
async def user(session: AsyncSession) -> User:
    user = make_user()
    session.add(user)
    await session.flush()
    return user


@pytest.fixture
async def section(session: AsyncSession) -> Section:
    path = Path(key="foundations", slug="foundations", title="Foundations", position=0)
    course = Course(path=path, key="statistics", slug="statistics", title="Statistics", position=0)
    section = Section(course=course, key="averages", title="Averages", position=0)
    session.add(section)
    await session.flush()
    return section


@pytest.fixture
async def lesson(session: AsyncSession, section: Section) -> Lesson:
    lesson = make_lesson(section, "mean")
    session.add(lesson)
    await session.flush()
    return lesson


async def count(session: AsyncSession, model: type[Base]) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


async def assert_rejected(session: AsyncSession, row: Base, constraint: str) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        async with session.begin_nested():
            session.add(row)


async def test_curriculum_loads_in_order(session: AsyncSession, section: Section) -> None:
    first = make_lesson(section, "mean", position=1)
    second = make_lesson(section, "median", position=2, prerequisites=[first])
    session.add_all([second, first])
    await session.flush()
    session.expunge_all()

    path = await session.scalar(
        select(Path).options(
            selectinload(Path.courses)
            .selectinload(Course.sections)
            .selectinload(Section.lessons)
            .selectinload(Lesson.prerequisites)
        )
    )

    assert path is not None
    lessons = path.courses[0].sections[0].lessons
    assert [lesson.slug for lesson in lessons] == ["mean", "median"]
    assert [lesson.slug for lesson in lessons[1].prerequisites] == ["mean"]


async def test_generated_values_are_available_after_writes(
    session: AsyncSession, lesson: Lesson
) -> None:
    assert lesson.updated_at.tzinfo is not None
    assert lesson.learning_objectives == []

    lesson.title = "Arithmetic mean"
    await session.flush()

    # Would raise if the value had to be loaded implicitly.
    assert lesson.updated_at is not None


@pytest.mark.parametrize(
    ("make_row", "constraint"),
    [
        (lambda: User(email="ADA@example.org", username="x", hashed_password="h"), "email_lower"),
        (
            lambda: User(email="x@example.org", username="Ada", hashed_password="h"),
            "username_lower",
        ),
        (lambda: User(email="x@example.org", username="x"), "has_login_method"),
    ],
)
async def test_invalid_accounts_are_rejected(
    session: AsyncSession, user: User, make_row: Callable[[], User], constraint: str
) -> None:
    await assert_rejected(session, make_row(), constraint)


async def test_github_only_accounts_are_allowed_once(session: AsyncSession) -> None:
    session.add(User(email="a@example.org", username="a", github_id=2**40))
    await session.flush()

    duplicate = User(email="b@example.org", username="b", github_id=2**40)
    await assert_rejected(session, duplicate, "uq_users_github_id")


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"key": "mean"}, "uq_lessons_key"),
        ({"slug": "mean"}, "uq_lessons_slug_active"),
        ({"position": -1}, "position_not_negative"),
        ({"estimated_minutes": 0}, "estimated_minutes_positive"),
    ],
)
async def test_invalid_lessons_are_rejected(
    session: AsyncSession,
    section: Section,
    lesson: Lesson,
    values: dict[str, object],
    constraint: str,
) -> None:
    row = make_lesson(section, "median", **values)
    await assert_rejected(session, row, constraint)


async def test_only_one_active_path_is_the_default(session: AsyncSession) -> None:
    session.add(Path(key="a", slug="a", title="A", position=0, is_default=True))
    await session.flush()

    second = Path(key="b", slug="b", title="B", position=1, is_default=True)
    await assert_rejected(session, second, "uq_paths_default_active")


async def test_archived_lesson_releases_its_slug_but_not_its_key(
    session: AsyncSession, section: Section, lesson: Lesson
) -> None:
    lesson.archived_at = datetime.now(UTC)
    session.add(make_lesson(section, "new-mean", slug="mean"))
    await session.flush()

    await assert_rejected(session, make_lesson(section, "mean", slug="other"), "uq_lessons_key")


async def test_lesson_is_completed_at_most_once(
    session: AsyncSession, user: User, lesson: Lesson
) -> None:
    session.add(LessonCompletion(user_id=user.id, lesson_id=lesson.id))
    await session.flush()

    duplicate = LessonCompletion(user_id=user.id, lesson_id=lesson.id)
    await assert_rejected(session, duplicate, "uq_lesson_completions_user_id_lesson_id")


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"repo_url": "javascript:alert(1)"}, "repo_url_https"),
        ({"notebook_or_demo_url": "http://example.org"}, "notebook_or_demo_url_https"),
    ],
)
async def test_unsafe_submission_links_are_rejected(
    session: AsyncSession, user: User, lesson: Lesson, values: dict[str, str], constraint: str
) -> None:
    row = ProjectSubmission(
        user_id=user.id, lesson_id=lesson.id, **({"repo_url": REPO_URL} | values)
    )
    await assert_rejected(session, row, constraint)


async def test_submission_is_private_by_default_and_unique(
    session: AsyncSession, user: User, lesson: Lesson
) -> None:
    submission = ProjectSubmission(user_id=user.id, lesson_id=lesson.id, repo_url=REPO_URL)
    session.add(submission)
    await session.flush()
    assert submission.is_public is False

    duplicate = ProjectSubmission(user_id=user.id, lesson_id=lesson.id, repo_url=REPO_URL)
    await assert_rejected(session, duplicate, "uq_project_submissions_user_id_lesson_id")


async def test_moving_and_archiving_a_lesson_keeps_learner_history(
    session: AsyncSession, user: User, section: Section, lesson: Lesson
) -> None:
    session.add(LessonCompletion(user_id=user.id, lesson_id=lesson.id))
    session.add(ProjectSubmission(user_id=user.id, lesson_id=lesson.id, repo_url=REPO_URL))
    await session.flush()

    lesson.section = Section(course=section.course, key="moved", title="Moved", position=1)
    lesson.title, lesson.slug, lesson.position = "Renamed", "renamed", 9
    lesson.archived_at = datetime.now(UTC)
    await session.commit()

    assert await count(session, LessonCompletion) == 1
    assert await count(session, ProjectSubmission) == 1


@pytest.mark.parametrize("history", [LessonCompletion, ProjectSubmission])
@pytest.mark.parametrize("through_orm", [True, False])
async def test_lesson_with_history_cannot_be_deleted(
    session: AsyncSession,
    user: User,
    lesson: Lesson,
    history: type[LessonCompletion | ProjectSubmission],
    through_orm: bool,
) -> None:
    values = {"repo_url": REPO_URL} if history is ProjectSubmission else {}
    session.add(history(user_id=user.id, lesson_id=lesson.id, **values))
    await session.flush()

    with pytest.raises(IntegrityError, match=f"fk_{history.__tablename__}_lesson_id_lessons"):
        async with session.begin_nested():
            if through_orm:
                await session.delete(lesson)
            else:
                await session.execute(delete(Lesson).where(Lesson.id == lesson.id))

    assert await count(session, history) == 1


@pytest.mark.parametrize("model", [Path, Course, Section])
async def test_curriculum_parents_with_children_cannot_be_deleted(
    session: AsyncSession, lesson: Lesson, model: type[Path | Course | Section]
) -> None:
    with pytest.raises(IntegrityError, match="foreign key"):
        async with session.begin_nested():
            await session.execute(delete(model))

    assert await count(session, Lesson) == 1


async def test_deleting_an_account_removes_only_its_own_data(
    session: AsyncSession, user: User, lesson: Lesson
) -> None:
    other = make_user("grace")
    session.add(other)
    await session.flush()
    for owner in (user, other):
        session.add_all(
            [
                LessonCompletion(user_id=owner.id, lesson_id=lesson.id),
                ProjectSubmission(user_id=owner.id, lesson_id=lesson.id, repo_url=REPO_URL),
                UserSession(
                    user_id=owner.id,
                    token_hash=owner.username,
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                ),
            ]
        )
    await session.flush()

    await session.delete(user)
    await session.flush()

    for model in (LessonCompletion, ProjectSubmission, UserSession):
        assert (await session.scalars(select(model.user_id))).all() == [other.id]
    assert await count(session, Lesson) == 1


async def test_curriculum_revision_is_recorded_once(session: AsyncSession) -> None:
    def make_sync() -> CurriculumSync:
        return CurriculumSync(
            repository="org/ds-curriculum",
            revision="a" * 40,
            sequence=1,
            status=SyncStatus.RUNNING,
        )

    session.add(make_sync())
    await session.flush()
    session.expunge_all()

    saved = await session.scalar(select(CurriculumSync))
    assert saved is not None
    assert saved.status is SyncStatus.RUNNING
    await assert_rejected(session, make_sync(), "uq_curriculum_syncs_repository_revision")
