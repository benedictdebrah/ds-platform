"""The curriculum manifest: the source of truth for curriculum structure."""

from collections import Counter
from collections.abc import Hashable, Iterable, Iterator
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    UrlConstraints,
    ValidationError,
    model_validator,
)

# Path segments cannot start with a dot, which also rules out "..".
SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9._-]*"

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=200)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
SourcePath = Annotated[
    str, StringConstraints(pattern=rf"^({SEGMENT}/)*{SEGMENT}\.qmd$", max_length=500)
]
HttpsUrl = Annotated[AnyHttpUrl, UrlConstraints(allowed_schemes=["https"], max_length=2000)]


class ManifestError(ValueError):
    """The manifest cannot be parsed or breaks a rule."""


class ManifestModel(BaseModel):
    # Unknown fields are errors, so that misspelled names are noticed.
    model_config = ConfigDict(extra="forbid", frozen=True)


class ManifestLesson(ManifestModel):
    key: Identifier
    slug: Identifier
    title: Title
    source: SourcePath
    is_project: bool = False
    colab_url: HttpsUrl | None = None
    learning_objectives: list[Line] = Field(default=[], max_length=20)
    prerequisites: list[Identifier] = Field(default=[], max_length=20)
    estimated_minutes: int | None = Field(default=None, ge=1, le=6000)


class ManifestSection(ManifestModel):
    key: Identifier
    title: Title
    lessons: list[ManifestLesson] = []


class ManifestCourse(ManifestModel):
    key: Identifier
    slug: Identifier
    title: Title
    description: str = ""
    sections: list[ManifestSection] = []


class ManifestPath(ManifestModel):
    key: Identifier
    slug: Identifier
    title: Title
    description: str = ""
    is_default: bool = False
    courses: list[ManifestCourse] = []


class Manifest(ManifestModel):
    """Items appear to learners in the order they are listed."""

    version: Literal[1]
    # An empty manifest would archive the whole curriculum, so it is assumed to be a mistake.
    paths: list[ManifestPath] = Field(min_length=1)

    def courses(self) -> Iterator[ManifestCourse]:
        return (course for path in self.paths for course in path.courses)

    def sections(self) -> Iterator[ManifestSection]:
        return (section for course in self.courses() for section in course.sections)

    def lessons(self) -> Iterator[ManifestLesson]:
        return (lesson for section in self.sections() for lesson in section.lessons)

    @model_validator(mode="after")
    def check_uniqueness(self) -> Self:
        lessons = list(self.lessons())
        _require_unique("path key", (path.key for path in self.paths))
        _require_unique("path slug", (path.slug for path in self.paths))
        _require_unique("course key", (course.key for course in self.courses()))
        for path in self.paths:
            _require_unique(f"course slug in {path.key}", (course.slug for course in path.courses))
        _require_unique("section key", (section.key for section in self.sections()))
        _require_unique("lesson key", (lesson.key for lesson in lessons))
        _require_unique("lesson slug", (lesson.slug for lesson in lessons))
        _require_unique("lesson source", (lesson.source for lesson in lessons))
        if sum(path.is_default for path in self.paths) > 1:
            raise ValueError("only one path can be the default")
        return self

    @model_validator(mode="after")
    def check_prerequisites(self) -> Self:
        prerequisites = {lesson.key: lesson.prerequisites for lesson in self.lessons()}
        for key, required in prerequisites.items():
            _require_unique(f"prerequisite of {key}", required)
            if unknown := sorted(set(required) - prerequisites.keys()):
                raise ValueError(f"unknown prerequisite of {key}: {', '.join(unknown)}")
        try:
            TopologicalSorter(prerequisites).prepare()
        except CycleError as error:
            raise ValueError(f"prerequisite cycle: {' -> '.join(error.args[1])}") from None
        return self


def _require_unique(label: str, values: Iterable[str]) -> None:
    if repeated := sorted(value for value, uses in Counter(values).items() if uses > 1):
        raise ValueError(f"duplicate {label}: {', '.join(repeated)}")


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that rejects repeated mapping keys instead of keeping the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        if len(set(map(repr, keys))) != len(keys):
            raise yaml.constructor.ConstructorError(
                None, None, "a mapping contains a repeated key", node.start_mark
            )
        return super().construct_mapping(node, deep)


def parse_manifest(source: bytes) -> Manifest:
    """Parse and validate YAML, raising ManifestError with a readable explanation."""
    try:
        data = yaml.load(source, Loader=_UniqueKeyLoader)  # noqa: S506 - extends SafeLoader
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        raise ManifestError(f"invalid YAML: {error}") from error
    try:
        return Manifest.model_validate(data)
    except ValidationError as error:
        raise ManifestError(describe_validation_error(error)) from error


def describe_validation_error(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, detail['loc'])) or 'document'}: {detail['msg']}"
        for detail in error.errors(include_url=False, include_input=False)
    )
