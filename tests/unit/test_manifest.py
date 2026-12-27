from collections.abc import Callable
from typing import Any

import pytest
import yaml

from app.schemas.manifest import ManifestError, parse_manifest
from tests.publishing import SAMPLE_MANIFEST, lesson_entries, sample_manifest

type Change = Callable[[dict[str, Any]], object]


def test_sample_manifest_is_valid() -> None:
    manifest = parse_manifest(SAMPLE_MANIFEST.read_bytes())

    assert [course.key for course in manifest.courses()] == [
        "descriptive-statistics",
        "python-basics",
    ]
    assert [lesson.key for lesson in manifest.lessons() if lesson.is_project] == [
        "project-summarize-a-dataset"
    ]


def lesson(index: int, **values: object) -> Change:
    return lambda manifest: lesson_entries(manifest)[index].update(values)


def add_path(**values: object) -> Change:
    path = {"key": "new", "slug": "new", "title": "New"} | values
    return lambda manifest: manifest["paths"].append(path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda manifest: manifest.update(version=2), "version"),
        (lambda manifest: manifest.update(paths=[]), "paths"),
        (add_path(key="foundations"), "duplicate path key: foundations"),
        (add_path(slug="foundations"), "duplicate path slug: foundations"),
        (add_path(is_default=True), "only one path can be the default"),
        (lesson(1, key="mean-and-median", prerequisites=[]), "duplicate lesson key"),
        (lesson(1, slug="mean-and-median"), "duplicate lesson slug"),
        (lesson(1, prerequisites=["missing"]), "unknown prerequisite of measures-of-spread"),
        (lesson(0, prerequisites=["measures-of-spread"]), "prerequisite cycle"),
        (lesson(0, prerequisites=["mean-and-median"]), "prerequisite cycle"),
        (lesson(0, titel="Typo"), "titel"),
        (lesson(0, title="  "), "title"),
        (lesson(0, slug="Not A Slug"), "slug"),
        (lesson(0, estimated_minutes=0), "estimated_minutes"),
        (lesson(0, colab_url="javascript:alert(1)"), "colab_url"),
        (lesson(0, source="../secret.qmd"), "source"),
        (lesson(0, source="/etc/lesson.qmd"), "source"),
        (lesson(0, source="paths/lesson.html"), "source"),
    ],
)
def test_invalid_manifests_are_explained(change: Change, message: str) -> None:
    manifest = sample_manifest()
    change(manifest)

    with pytest.raises(ManifestError, match=message):
        parse_manifest(yaml.safe_dump(manifest).encode())


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (b"paths: [", "invalid YAML"),
        (b"\xff\xfe\xfa", "invalid YAML"),
        (b"", "document"),
        (b"version: 1\nversion: 1\npaths: []", "repeated key"),
        (b"!!python/object/apply:os.getcwd []", "invalid YAML"),
    ],
)
def test_unreadable_documents_are_explained(source: bytes, message: str) -> None:
    with pytest.raises(ManifestError, match=message):
        parse_manifest(source)
