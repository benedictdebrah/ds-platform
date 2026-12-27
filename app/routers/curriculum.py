"""Learning paths, courses, lessons and the files that lessons refer to."""

import re
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request, Response, status
from fastapi.responses import RedirectResponse

from app.core.auth import OptionalUserDep, SettingsDep
from app.core.database import SessionDep
from app.core.templating import render
from app.routers.parameters import Slug
from app.schemas.manifest import SEGMENT
from app.services import curriculum, progress
from app.services.content_loader import (
    CONTENT_URL,
    REVISIONS_PREFIX,
    ContentUnavailableError,
    LoaderDep,
    load_lesson,
)
from app.services.storage import ContentNotFoundError

router = APIRouter(tags=["curriculum"], include_in_schema=False)

ABOUT_SOURCE = "about.qmd"

# Scripts and HTML pages are deliberately not served: lessons cannot run their own code.
ASSET_TYPES = {
    ".avif": "image/avif",
    ".csv": "text/csv; charset=utf-8",
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
LESSON_SUFFIXES = {".html", ".qmd"}
ASSET_PATH = re.compile(rf"({SEGMENT}/)*{SEGMENT}")
ASSET_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    # Applies when an image is opened on its own: SVG files can contain scripts.
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
}

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND)


@router.get("/")
async def home(request: Request, session: SessionDep, user: OptionalUserDep) -> Response:
    return render(request, "home.html", user, paths=await curriculum.list_paths(session))


@router.get("/about")
async def show_about(
    request: Request,
    session: SessionDep,
    user: OptionalUserDep,
    loader: LoaderDep,
    settings: SettingsDep,
) -> Response:
    """Show the page about the project, which is written in the curriculum repository."""
    page = await curriculum.find_about(session)
    # Storage can be slow, so the database connection is returned first.
    await session.close()
    content = await load_lesson(loader, *page) if page else None
    failed = page is not None and content is None
    return render(
        request,
        "about.html",
        user,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE if failed else status.HTTP_200_OK,
        failed=failed,
        content=content,
        edit_url=_edit_url(settings.curriculum_repository, ABOUT_SOURCE) if page else None,
    )


@router.get("/paths/{slug}")
async def show_path(
    slug: Slug, request: Request, session: SessionDep, user: OptionalUserDep
) -> Response:
    path = await curriculum.find_path(session, slug)
    if path is None:
        raise NOT_FOUND
    completed = await progress.completed_lessons(session, user) if user else set()
    return render(
        request,
        "curriculum/path.html",
        user,
        path=path,
        progress=progress.measure_path(path, completed) if user else None,
    )


@router.get("/paths/{path_slug}/{slug}")
async def show_course(
    path_slug: Slug, slug: Slug, request: Request, session: SessionDep, user: OptionalUserDep
) -> Response:
    course = await curriculum.find_course(session, path_slug, slug)
    if course is None:
        raise NOT_FOUND
    context = await progress.course_context(session, user, course)
    return render(request, "curriculum/course.html", user, course=course, **context)


@router.get("/lessons/{slug}")
async def show_lesson(
    slug: Slug,
    request: Request,
    session: SessionDep,
    user: OptionalUserDep,
    loader: LoaderDep,
    settings: SettingsDep,
) -> Response:
    view = await curriculum.find_lesson(session, slug)
    if view is None:
        raise NOT_FOUND
    context = await progress.course_context(session, user, view.course)
    submission = (
        await progress.find_submission(session, user, view.lesson)
        if user and view.lesson.is_project
        else None
    )
    # Storage can be slow, so the database connection is returned first.
    await session.close()
    content = await load_lesson(loader, view.lesson.rendered_html_url, view.lesson.content_checksum)
    return render(
        request,
        "lessons/lesson.html",
        user,
        status_code=(
            status.HTTP_200_OK if content is not None else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        view=view,
        content=content,
        files_url=_files_url(view.lesson.rendered_html_url),
        submission=submission,
        edit_url=_edit_url(settings.curriculum_repository, view.lesson.github_path),
        **context,
    )


def _edit_url(repository: str | None, source: str) -> str | None:
    """Return GitHub's editor for a page. It offers visitors a copy to work in."""
    return f"https://github.com/{repository}/edit/main/{source}" if repository else None


def _files_url(location: str | None) -> str | None:
    """Return where the files of a lesson's revision are, for code that reads them."""
    if location is None:
        return None
    revision = location.removeprefix(REVISIONS_PREFIX).split("/")[0]
    return f"{CONTENT_URL}/{revision}/"


@router.get("/content/{revision}/{path:path}")
async def show_asset(
    revision: Annotated[str, Path(pattern=r"^[0-9a-f]{40}$")],
    path: str,
    session: SessionDep,
    loader: LoaderDep,
) -> Response:
    """Serve an image or data file, or redirect a link between lessons to the right page."""
    if not ASSET_PATH.fullmatch(path):
        raise NOT_FOUND
    file = PurePosixPath(path)
    suffix = file.suffix.lower()
    if suffix in LESSON_SUFFIXES:
        slug = await curriculum.find_lesson_slug_by_source(session, str(file.with_suffix(".qmd")))
        if slug is None:
            raise NOT_FOUND
        return RedirectResponse(f"/lessons/{slug}", status.HTTP_307_TEMPORARY_REDIRECT)
    if suffix not in ASSET_TYPES:
        raise NOT_FOUND
    try:
        content = await loader.asset(revision, path)
    except ContentNotFoundError as error:
        raise NOT_FOUND from error
    except ContentUnavailableError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE) from error
    return Response(content, media_type=ASSET_TYPES[suffix], headers=ASSET_HEADERS)
