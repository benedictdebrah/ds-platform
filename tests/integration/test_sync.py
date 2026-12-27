import asyncio
from pathlib import Path as FilePath
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.core.database import Database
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
)
from app.schemas.publication import PublicationNotice
from app.services.storage import LocalStorage
from app.services.sync_service import (
    StorageUnavailableError,
    SyncError,
    SyncOutcome,
    SyncResult,
    synchronize,
)
from tests.publishing import lesson_entries, publish, sample_manifest, sha256

pytestmark = pytest.mark.integration

APPLIED = SyncOutcome.APPLIED


class Curriculum:
    """Publishes and synchronizes revisions, and reads the resulting tables."""

    def __init__(self, database: Database, root: FilePath) -> None:
        self.database = database
        self.root = root
        self.storage = LocalStorage(root)

    async def deliver(self, notice: PublicationNotice) -> SyncResult:
        async for session in self.database.session():
            return await synchronize(session, self.storage, notice)
        raise AssertionError

    async def sync(self, manifest: dict[str, Any], sequence: int, **options: Any) -> SyncResult:
        return await self.deliver(publish(self.root, manifest, sequence, **options))

    async def rows[T: Base](self, model: type[T]) -> list[T]:
        async for session in self.database.session():
            return list(await session.scalars(select(model)))
        raise AssertionError

    async def lessons(self) -> dict[str, Lesson]:
        query = select(Lesson).options(selectinload(Lesson.prerequisites))
        async for session in self.database.session():
            return {lesson.key: lesson for lesson in await session.scalars(query)}
        raise AssertionError

    async def complete(self, key: str) -> None:
        """Record a completion and a submission for one lesson."""
        lesson = (await self.lessons())[key]
        async for session in self.database.session():
            user = User(email="ada@example.org", username="ada", hashed_password="hash")
            session.add(user)
            await session.flush()
            ids = {"user_id": user.id, "lesson_id": lesson.id}
            session.add(LessonCompletion(**ids))
            session.add(ProjectSubmission(**ids, repo_url="https://github.com/ada/project"))
            await session.commit()

    async def assert_history_kept(self, lesson: Lesson) -> None:
        completions = await self.rows(LessonCompletion)
        submissions = await self.rows(ProjectSubmission)
        assert [row.lesson_id for row in completions] == [lesson.id]
        assert [row.lesson_id for row in submissions] == [lesson.id]


@pytest.fixture
def curriculum(database: Database, tmp_path: FilePath) -> Curriculum:
    return Curriculum(database, tmp_path)


async def test_first_sync_creates_the_curriculum(curriculum: Curriculum) -> None:
    result = await curriculum.sync(sample_manifest(), 1)

    assert result == SyncResult(APPLIED, created=9)
    lessons = await curriculum.lessons()
    project = lessons["project-summarize-a-dataset"]
    assert project.is_project
    assert project.position == 2
    assert {lesson.key for lesson in project.prerequisites} == {
        "mean-and-median",
        "measures-of-spread",
    }
    mean = lessons["mean-and-median"]
    assert mean.content_checksum == sha256(b"<p>mean-and-median</p>")
    assert mean.rendered_html_url == (
        f"revisions/{1:040x}/paths/foundations/statistics/section-01/lesson-01.html"
    )
    assert len(mean.learning_objectives) == 2


async def test_repeated_delivery_changes_nothing(curriculum: Curriculum) -> None:
    notice = publish(curriculum.root, sample_manifest(), 1)
    await curriculum.deliver(notice)

    assert await curriculum.deliver(notice) == SyncResult(SyncOutcome.ALREADY_APPLIED)
    assert len(await curriculum.lessons()) == 4
    assert len(await curriculum.rows(CurriculumSync)) == 1


async def test_unchanged_curriculum_creates_no_duplicates(curriculum: Curriculum) -> None:
    await curriculum.sync(sample_manifest(), 1)
    before = await curriculum.lessons()

    assert await curriculum.sync(sample_manifest(), 2) == SyncResult(APPLIED)

    after = await curriculum.lessons()
    assert {key: lesson.id for key, lesson in after.items()} == {
        key: lesson.id for key, lesson in before.items()
    }
    lesson = after["mean-and-median"]
    assert lesson.updated_at == before["mean-and-median"].updated_at
    assert lesson.rendered_html_url is not None
    assert f"{2:040x}" in lesson.rendered_html_url
    for model, count in ((Path, 1), (Course, 2), (Section, 2)):
        assert len(await curriculum.rows(model)) == count


async def test_simultaneous_deliveries_are_applied_once(curriculum: Curriculum) -> None:
    notice = publish(curriculum.root, sample_manifest(), 1)

    results = await asyncio.gather(*(curriculum.deliver(notice) for _ in range(4)))

    assert sorted(result.outcome for result in results) == ["already_applied"] * 3 + ["applied"]
    assert len(await curriculum.lessons()) == 4


async def test_reordering_and_moving_keeps_history(curriculum: Curriculum) -> None:
    manifest = sample_manifest()
    await curriculum.sync(manifest, 1)
    await curriculum.complete("mean-and-median")

    statistics, python = manifest["paths"][0]["courses"]
    lessons = statistics["sections"][0]["lessons"]
    lessons.reverse()
    moved = lessons.pop()
    moved.update(title="Averages", slug="averages", source="paths/moved.qmd")
    python["sections"][0]["lessons"].append(moved)
    await curriculum.sync(manifest, 2)

    after = await curriculum.lessons()
    assert len(after) == 4
    assert after["project-summarize-a-dataset"].position == 0
    assert after["mean-and-median"].position == 1
    assert after["mean-and-median"].slug == "averages"
    assert after["mean-and-median"].section_id == after["python-values-and-variables"].section_id
    await curriculum.assert_history_kept(after["mean-and-median"])


async def test_new_content_keeps_history(curriculum: Curriculum) -> None:
    await curriculum.sync(sample_manifest(), 1)
    await curriculum.complete("mean-and-median")
    before = (await curriculum.lessons())["mean-and-median"]

    result = await curriculum.sync(sample_manifest(), 2, content={"mean-and-median": "<p>New</p>"})

    after = (await curriculum.lessons())["mean-and-median"]
    assert result == SyncResult(APPLIED, updated=1)
    assert after.content_checksum == sha256(b"<p>New</p>")
    assert after.updated_at > before.updated_at
    await curriculum.assert_history_kept(after)


async def test_removed_lesson_is_archived_and_can_return(curriculum: Curriculum) -> None:
    await curriculum.sync(sample_manifest(), 1)
    await curriculum.complete("project-summarize-a-dataset")
    shorter = sample_manifest()
    shorter["paths"][0]["courses"][0]["sections"][0]["lessons"].pop()

    assert await curriculum.sync(shorter, 2) == SyncResult(APPLIED, archived=1)
    removed = (await curriculum.lessons())["project-summarize-a-dataset"]
    assert removed.archived_at is not None
    await curriculum.assert_history_kept(removed)

    assert await curriculum.sync(shorter, 3) == SyncResult(APPLIED)
    unchanged = (await curriculum.lessons())["project-summarize-a-dataset"]
    assert unchanged.archived_at == removed.archived_at

    await curriculum.sync(sample_manifest(), 4)
    returned = (await curriculum.lessons())["project-summarize-a-dataset"]
    assert returned.archived_at is None
    await curriculum.assert_history_kept(returned)


async def test_unique_values_can_be_swapped(curriculum: Curriculum) -> None:
    manifest = sample_manifest()
    manifest["paths"].append({"key": "advanced", "slug": "advanced", "title": "Advanced"})
    await curriculum.sync(manifest, 1)

    first, second = manifest["paths"]
    for pair in ((first, second), first["courses"], lesson_entries(manifest)[:2]):
        pair[0]["slug"], pair[1]["slug"] = pair[1]["slug"], pair[0]["slug"]
    first["is_default"], second["is_default"] = False, True
    await curriculum.sync(manifest, 2)

    lessons = await curriculum.lessons()
    assert lessons["mean-and-median"].slug == "measures-of-spread"
    assert lessons["measures-of-spread"].slug == "mean-and-median"
    paths = {path.key: path for path in await curriculum.rows(Path)}
    assert paths["advanced"].slug == "foundations"
    assert paths["advanced"].is_default
    items: list[Lesson | Path | Course] = [
        *lessons.values(),
        *paths.values(),
        *await curriculum.rows(Course),
    ]
    assert all(item.archived_at is None for item in items)


async def test_changed_prerequisites_are_applied(curriculum: Curriculum) -> None:
    manifest = sample_manifest()
    await curriculum.sync(manifest, 1)
    lesson_entries(manifest)[1]["prerequisites"] = ["python-values-and-variables"]

    assert await curriculum.sync(manifest, 2) == SyncResult(APPLIED, updated=1)

    lesson = (await curriculum.lessons())["measures-of-spread"]
    assert [required.key for required in lesson.prerequisites] == ["python-values-and-variables"]


async def test_late_delivery_of_an_older_revision_is_ignored(curriculum: Curriculum) -> None:
    older = publish(curriculum.root, sample_manifest(), 1)
    newer = sample_manifest()
    newer["paths"][0]["title"] = "Newer"
    await curriculum.sync(newer, 2)

    assert await curriculum.deliver(older) == SyncResult(SyncOutcome.OUTDATED)
    assert [path.title for path in await curriculum.rows(Path)] == ["Newer"]


async def test_older_revision_can_be_published_again(curriculum: Curriculum) -> None:
    original = "a" * 40
    changed = sample_manifest()
    changed["paths"][0]["title"] = "Mistake"
    await curriculum.sync(sample_manifest(), 1, revision=original)
    await curriculum.sync(changed, 2)

    await curriculum.sync(sample_manifest(), 3, revision=original)

    assert [path.title for path in await curriculum.rows(Path)] == ["Foundations"]


async def test_failed_revision_changes_nothing_and_can_be_retried(curriculum: Curriculum) -> None:
    await curriculum.sync(sample_manifest(), 1)
    broken = sample_manifest()
    broken["paths"][0]["title"] = "Broken"
    broken["paths"][0]["courses"][0]["slug"] = "Not A Slug"

    with pytest.raises(SyncError, match="slug"):
        await curriculum.sync(broken, 2)

    assert [path.title for path in await curriculum.rows(Path)] == ["Foundations"]
    record = next(row for row in await curriculum.rows(CurriculumSync) if row.sequence == 2)
    assert record.status is SyncStatus.FAILED
    assert record.error is not None
    assert "slug" in record.error
    assert record.finished_at is not None

    assert (await curriculum.sync(sample_manifest(), 2)).outcome is APPLIED
    records = await curriculum.rows(CurriculumSync)
    assert [row.status for row in records] == [SyncStatus.SUCCEEDED] * 2
    assert all(row.error is None for row in records)


async def test_database_failure_rolls_everything_back(
    curriculum: Curriculum, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("interrupted")

    monkeypatch.setattr("app.services.sync_service._set_prerequisites", fail)

    with pytest.raises(RuntimeError, match="interrupted"):
        await curriculum.sync(sample_manifest(), 1)

    for model in (Path, Course, Section, Lesson, CurriculumSync):
        assert await curriculum.rows(model) == []


@pytest.mark.parametrize("name", ["publication.json", "curriculum_manifest.yaml"])
async def test_altered_or_missing_files_are_rejected(curriculum: Curriculum, name: str) -> None:
    notice = publish(curriculum.root, sample_manifest(), 1)
    file = curriculum.root / "revisions" / notice.revision / name

    file.write_bytes(file.read_bytes() + b" ")
    with pytest.raises(SyncError, match="does not match its checksum"):
        await curriculum.deliver(notice)

    file.unlink()
    with pytest.raises(SyncError, match="missing from storage"):
        await curriculum.deliver(notice)

    assert await curriculum.rows(Path) == []


async def test_unreachable_storage_is_reported_as_temporary(curriculum: Curriculum) -> None:
    class BrokenStorage:
        async def read(self, key: str) -> bytes:
            raise ConnectionError

    notice = publish(curriculum.root, sample_manifest(), 1)
    async for session in curriculum.database.session():
        with pytest.raises(StorageUnavailableError):
            await synchronize(session, BrokenStorage(), notice)

    assert (await curriculum.deliver(notice)).outcome is APPLIED


async def test_repositories_have_independent_sequences(curriculum: Curriculum) -> None:
    notice = publish(curriculum.root, sample_manifest(), 5)
    await curriculum.deliver(notice)

    async for session in curriculum.database.session():
        latest = await session.scalar(select(func.max(CurriculumSync.sequence)))
        assert latest == 5
    other = notice.model_copy(update={"repository": "example/fork", "sequence": 1})
    assert (await curriculum.deliver(other)).outcome is APPLIED
