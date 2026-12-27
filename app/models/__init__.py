"""Database models. Importing this package registers every table on ``Base.metadata``."""

from app.models.base import Base
from app.models.curriculum import (
    Course,
    CurriculumSync,
    Lesson,
    Path,
    Section,
    SyncStatus,
    lesson_prerequisites,
)
from app.models.progress import LessonCompletion, ProjectSubmission
from app.models.user import User, UserSession

__all__ = [
    "Base",
    "Course",
    "CurriculumSync",
    "Lesson",
    "LessonCompletion",
    "Path",
    "ProjectSubmission",
    "Section",
    "SyncStatus",
    "User",
    "UserSession",
    "lesson_prerequisites",
]
