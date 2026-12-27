"""Applies published curriculum revisions to the database.

A revision is applied completely or not at all. Items are matched by their permanent manifest key,
and items missing from the manifest are archived, so learner history is never affected.
"""

import hashlib
import logging
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Course, CurriculumSync, Lesson, Path, Section, SyncStatus
from app.schemas.manifest import (
    Manifest,
    ManifestError,
    describe_validation_error,
    parse_manifest,
)
from app.schemas.publication import Publication, PublicationNotice
from app.services.storage import ContentNotFoundError, ContentStorage

logger = logging.getLogger(__name__)

MANIFEST_NAME = "curriculum_manifest.yaml"
PUBLICATION_NAME = "publication.json"

# Arbitrary, but fixed: identifies the curriculum synchronization lock in PostgreSQL.
SYNC_LOCK_ID = 7_301_994_120

type Item = Path | Course | Section | Lesson
type ItemModel = type[Item]
type ItemValues = dict[str, object]
type ItemsByModel = dict[ItemModel, dict[str, Item]]

# Parents first.
ITEM_MODELS: tuple[ItemModel, ...] = (Path, Course, Section, Lesson)


class SyncError(Exception):
    """The published revision is unusable. Sending it again unchanged will not help."""


class StorageUnavailableError(SyncError):
    """Storage could not be read. Sending the notice again later may help."""


class SyncOutcome(StrEnum):
    APPLIED = "applied"
    ALREADY_APPLIED = "already_applied"
    OUTDATED = "outdated"


@dataclass
class SyncResult:
    outcome: SyncOutcome
    created: int = 0
    updated: int = 0
    archived: int = 0


def revision_prefix(revision: str) -> str:
    return f"revisions/{revision}"


async def synchronize(
    session: AsyncSession, storage: ContentStorage, notice: PublicationNotice
) -> SyncResult:
    """Apply a published revision, recording the outcome. Safe to repeat."""
    failure: SyncError | None = None
    async with session.begin():
        # Held until the transaction ends, so simultaneous deliveries run one after another.
        await session.execute(select(func.pg_advisory_xact_lock(SYNC_LOCK_ID)))

        current = await _latest_success(session, notice.repository)
        if current is not None and notice.sequence <= current.sequence:
            repeated = (notice.sequence, notice.revision) == (current.sequence, current.revision)
            outcome = SyncOutcome.ALREADY_APPLIED if repeated else SyncOutcome.OUTDATED
            logger.info("Curriculum revision %s ignored: %s", notice.revision, outcome)
            return SyncResult(outcome)

        record = await _start_record(session, notice)
        try:
            # A savepoint, so that a failure undoes the changes but keeps the record.
            async with session.begin_nested():
                manifest, publication = await load_publication(storage, notice)
                result = await apply_manifest(session, manifest, publication, notice.revision)
        except SyncError as error:
            failure = error
            record.status = SyncStatus.FAILED
            record.error = str(error)
        else:
            record.status = SyncStatus.SUCCEEDED
            about = publication.about
            record.about_html_url = (
                f"{revision_prefix(notice.revision)}/{about.path}" if about else None
            )
            record.about_checksum = about.sha256 if about else None
        record.finished_at = func.clock_timestamp()

    if failure is not None:
        logger.error("Curriculum revision %s failed: %s", notice.revision, failure)
        raise failure
    logger.info(
        "Curriculum revision %s applied: %d created, %d updated, %d archived",
        notice.revision,
        result.created,
        result.updated,
        result.archived,
    )
    return result


async def _latest_success(session: AsyncSession, repository: str) -> CurriculumSync | None:
    return await session.scalar(
        select(CurriculumSync)
        .where(
            CurriculumSync.repository == repository,
            CurriculumSync.status == SyncStatus.SUCCEEDED,
        )
        .order_by(CurriculumSync.sequence.desc())
        .limit(1)
    )


async def _start_record(session: AsyncSession, notice: PublicationNotice) -> CurriculumSync:
    """Create the revision's record, or reuse it for a retry or a return to an older revision."""
    record = await session.scalar(
        select(CurriculumSync).where(
            CurriculumSync.repository == notice.repository,
            CurriculumSync.revision == notice.revision,
        )
    )
    if record is None:
        record = CurriculumSync(repository=notice.repository, revision=notice.revision)
        session.add(record)
    record.sequence = notice.sequence
    record.status = SyncStatus.RUNNING
    record.error = None
    record.started_at = func.now()
    record.finished_at = None
    await session.flush()
    return record


async def load_publication(
    storage: ContentStorage, notice: PublicationNotice
) -> tuple[Manifest, Publication]:
    """Read a revision's index and manifest, checking them against the signed checksum."""
    index = await _read_verified(
        storage, notice.revision, PUBLICATION_NAME, notice.publication_sha256
    )
    try:
        publication = Publication.model_validate_json(index)
    except ValidationError as error:
        raise SyncError(f"{PUBLICATION_NAME}: {describe_validation_error(error)}") from error

    source = await _read_verified(
        storage, notice.revision, MANIFEST_NAME, publication.manifest_sha256
    )
    try:
        manifest = parse_manifest(source)
    except ManifestError as error:
        raise SyncError(f"{MANIFEST_NAME}: {error}") from error

    listed = {lesson.key for lesson in manifest.lessons()}
    if mismatched := sorted(listed ^ publication.lessons.keys()):
        raise SyncError(
            f"lessons differ between {MANIFEST_NAME} and {PUBLICATION_NAME}: "
            + ", ".join(mismatched)
        )
    return manifest, publication


async def _read_verified(storage: ContentStorage, revision: str, name: str, sha256: str) -> bytes:
    try:
        content = await storage.read(f"{revision_prefix(revision)}/{name}")
    except ContentNotFoundError as error:
        raise SyncError(f"{name} is missing from storage") from error
    except OSError as error:
        raise StorageUnavailableError(f"{name} could not be read from storage") from error
    if hashlib.sha256(content).hexdigest() != sha256:
        raise SyncError(f"{name} does not match its checksum")
    return content


async def apply_manifest(
    session: AsyncSession, manifest: Manifest, publication: Publication, revision: str
) -> SyncResult:
    """Make the curriculum tables match the manifest. The caller controls the transaction."""
    # Column defaults use the database clock, which can differ from this machine's.
    now = (await session.execute(select(func.now()))).scalar_one()
    result = SyncResult(SyncOutcome.APPLIED)
    existing = await _load_items(session)
    wanted = _wanted_items(manifest, publication, revision, existing)
    created: set[str] = set()
    updated: set[tuple[ItemModel, str]] = set()

    # Slugs and the default path are unique among active items, and PostgreSQL checks this row by
    # row. Archiving every changed item first frees those values, so that they can be swapped.
    for model in ITEM_MODELS:
        for key, item in existing[model].items():
            values = wanted[model].get(key)
            if values is None:
                if item.archived_at is None:
                    item.archived_at = now
                    result.archived += 1
            elif _has_changed(item, values):
                item.archived_at = item.archived_at or now
                updated.add((model, key))
    await session.flush()

    for model in ITEM_MODELS:
        for key, values in wanted[model].items():
            if key not in existing[model]:
                item = existing[model][key] = model(key=key, **values)
                if isinstance(item, Lesson):
                    item.prerequisites = []
                    created.add(key)
                session.add(item)
                result.created += 1
                continue
            item = existing[model][key]
            if isinstance(item, Lesson) and item.content_checksum != values["content_checksum"]:
                item.updated_at = now
            for name, value in values.items():
                setattr(item, name, value)

    lessons = {key: item for key, item in existing[Lesson].items() if isinstance(item, Lesson)}
    relinked = _set_prerequisites(manifest, lessons) - created
    updated.update((Lesson, key) for key in relinked)
    result.updated = len(updated)
    await session.flush()
    return result


async def _load_items(session: AsyncSession) -> ItemsByModel:
    """Load every curriculum item, including archived ones, by key."""
    lessons = await session.scalars(select(Lesson).options(selectinload(Lesson.prerequisites)))
    return {
        Path: {path.key: path for path in await session.scalars(select(Path))},
        Course: {course.key: course for course in await session.scalars(select(Course))},
        Section: {section.key: section for section in await session.scalars(select(Section))},
        Lesson: {lesson.key: lesson for lesson in lessons},
    }


def _wanted_items(
    manifest: Manifest, publication: Publication, revision: str, existing: ItemsByModel
) -> dict[ItemModel, dict[str, ItemValues]]:
    """Flatten the manifest into the column values each item should have."""
    wanted: dict[ItemModel, dict[str, ItemValues]] = {model: {} for model in ITEM_MODELS}

    def add(model: ItemModel, key: str, position: int, values: ItemValues) -> UUID:
        item = existing[model].get(key)
        item_id = item.id if item is not None else uuid4()
        wanted[model][key] = values | {"id": item_id, "position": position, "archived_at": None}
        return item_id

    for path_position, path in enumerate(manifest.paths):
        path_id = add(
            Path,
            path.key,
            path_position,
            {
                "title": path.title,
                "slug": path.slug,
                "description": path.description,
                "is_default": path.is_default,
            },
        )
        for course_position, course in enumerate(path.courses):
            course_id = add(
                Course,
                course.key,
                course_position,
                {
                    "path_id": path_id,
                    "title": course.title,
                    "slug": course.slug,
                    "description": course.description,
                },
            )
            for section_position, section in enumerate(course.sections):
                section_id = add(
                    Section,
                    section.key,
                    section_position,
                    {"course_id": course_id, "title": section.title},
                )
                for lesson_position, lesson in enumerate(section.lessons):
                    rendered = publication.lessons[lesson.key]
                    add(
                        Lesson,
                        lesson.key,
                        lesson_position,
                        {
                            "section_id": section_id,
                            "title": lesson.title,
                            "slug": lesson.slug,
                            "github_path": lesson.source,
                            "rendered_html_url": f"{revision_prefix(revision)}/{rendered.path}",
                            "content_checksum": rendered.sha256,
                            "colab_url": str(lesson.colab_url) if lesson.colab_url else None,
                            "is_project": lesson.is_project,
                            "learning_objectives": lesson.learning_objectives,
                            "estimated_minutes": lesson.estimated_minutes,
                        },
                    )
    return wanted


def _has_changed(item: Item, values: ItemValues) -> bool:
    # The rendered location contains the revision, so it differs every time.
    return any(
        getattr(item, name) != value
        for name, value in values.items()
        if name != "rendered_html_url"
    )


def _set_prerequisites(manifest: Manifest, lessons: dict[str, Lesson]) -> set[str]:
    """Update prerequisites and return the keys of the lessons that changed."""
    changed = set()
    for entry in manifest.lessons():
        lesson = lessons[entry.key]
        if {required.key for required in lesson.prerequisites} != set(entry.prerequisites):
            lesson.prerequisites = [lessons[key] for key in entry.prerequisites]
            changed.add(entry.key)
    return changed
