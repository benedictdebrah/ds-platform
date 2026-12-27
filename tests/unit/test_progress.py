from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models import Course, Lesson, Path, Section
from app.schemas.forms import field_errors
from app.schemas.progress import FIELD_MESSAGES, Submission
from app.services.progress import Progress, measure_path

REPOSITORY = "https://github.com/ada/project"


def make_path(*lesson_counts: int) -> Path:
    """Build a path with one course for each count of lessons."""
    return Path(
        id=uuid4(),
        courses=[
            Course(
                id=uuid4(),
                sections=[Section(lessons=[Lesson(id=uuid4()) for _ in range(count)])],
            )
            for count in lesson_counts
        ],
    )


@pytest.mark.parametrize(
    ("completed", "total", "percent", "is_complete"),
    [
        (0, 0, 0, False),
        (0, 3, 0, False),
        (1, 3, 33, False),
        (199, 200, 99, False),
        (3, 3, 100, True),
    ],
)
def test_percentages(completed: int, total: int, percent: int, is_complete: bool) -> None:
    progress = Progress(completed, total)

    assert progress.percent == percent
    assert progress.is_complete is is_complete


def test_path_progress_combines_its_courses() -> None:
    path = make_path(2, 1, 0)
    first, second, empty = path.courses
    lessons = first.sections[0].lessons

    # The last id stands for a lesson that is archived or in another path.
    result = measure_path(path, {lessons[0].id, second.sections[0].lessons[0].id, uuid4()})

    assert result.overall == Progress(2, 3)
    assert result.courses == {
        first.id: Progress(1, 2),
        second.id: Progress(1, 1),
        empty.id: Progress(0, 0),
    }
    assert result.next_lesson is lessons[1]


def test_finished_path_has_no_next_lesson() -> None:
    path = make_path(1)

    assert measure_path(path, {path.courses[0].sections[0].lessons[0].id}).next_lesson is None


@pytest.mark.parametrize(
    "url",
    [
        REPOSITORY,
        f"  {REPOSITORY}  ",
        "https://www.github.com/ada/my.project_1",
        f"{REPOSITORY}/tree/main/analysis",
    ],
)
def test_github_repositories_are_accepted(url: str) -> None:
    submission = Submission.model_validate({"repo_url": url, "notebook_or_demo_url": " "})

    assert str(submission.repo_url) == url.strip()
    assert submission.notebook_or_demo_url is None
    assert submission.is_public is False


@pytest.mark.parametrize(
    "url",
    [
        "",
        "github.com/ada/project",
        "http://github.com/ada/project",
        "javascript:alert(1)",
        "https://github.com",
        "https://github.com/ada",
        "https://github.com/ada/",
        "https://github.com.evil.example/ada/project",
        "https://github.com@evil.example/ada/project",
        "https://ada:token@github.com/ada/project",
        "https://gitlab.com/ada/project",
        REPOSITORY + "x" * 2000,
    ],
)
def test_other_repository_addresses_are_refused(url: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Submission.model_validate({"repo_url": url})

    assert list(field_errors(caught.value, FIELD_MESSAGES)) == ["repo_url"]


@pytest.mark.parametrize(
    "url", ["http://example.org", "javascript:alert(1)", "demo", "https://ada:token@example.org"]
)
def test_unsafe_demo_addresses_are_refused(url: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Submission.model_validate({"repo_url": REPOSITORY, "notebook_or_demo_url": url})

    assert list(field_errors(caught.value, FIELD_MESSAGES)) == ["notebook_or_demo_url"]
