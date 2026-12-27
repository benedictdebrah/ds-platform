"""Builds published curriculum revisions the way the publishing workflow does."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from app.schemas.publication import PublicationNotice

REPOSITORY = "example/ds-curriculum"
SAMPLE_MANIFEST = Path(__file__).parents[1] / "docs" / "examples" / "curriculum_manifest.yaml"


def sample_manifest() -> dict[str, Any]:
    manifest: dict[str, Any] = yaml.safe_load(SAMPLE_MANIFEST.read_bytes())
    return manifest


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def lesson_entries(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        lesson
        for path in manifest["paths"]
        for course in path.get("courses", [])
        for section in course.get("sections", [])
        for lesson in section.get("lessons", [])
    ]


def publish(
    root: Path,
    manifest: dict[str, Any],
    sequence: int,
    *,
    revision: str | None = None,
    content: dict[str, str] | None = None,
    about: str | None = None,
) -> PublicationNotice:
    """Write a revision below root and return its notice. Content maps lesson keys to HTML."""
    revision = revision or f"{sequence:040x}"
    folder = root / "revisions" / revision
    folder.mkdir(parents=True, exist_ok=True)

    lessons = {}
    for lesson in lesson_entries(manifest):
        html = (content or {}).get(lesson["key"], f"<p>{lesson['key']}</p>").encode()
        path = lesson["source"].removesuffix(".qmd") + ".html"
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(html)
        lessons[lesson["key"]] = {"path": path, "sha256": sha256(html)}

    source = yaml.safe_dump(manifest, sort_keys=False).encode()
    (folder / "curriculum_manifest.yaml").write_bytes(source)
    publication: dict[str, Any] = {"manifest_sha256": sha256(source), "lessons": lessons}
    if about is not None:
        (folder / "about.html").write_bytes(about.encode())
        publication["about"] = {"path": "about.html", "sha256": sha256(about.encode())}
    index = json.dumps(publication).encode()
    (folder / "publication.json").write_bytes(index)
    return PublicationNotice(
        repository=REPOSITORY,
        revision=revision,
        sequence=sequence,
        publication_sha256=sha256(index),
    )
