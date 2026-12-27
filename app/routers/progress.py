"""Lesson completion, project submissions and the learner's dashboard.

The learner always comes from the login session, so no request can name someone else's progress.
"""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUserDep, OptionalUserDep
from app.core.database import SessionDep
from app.core.templating import is_partial, render
from app.routers.parameters import Slug
from app.schemas.forms import field_errors
from app.schemas.progress import FIELD_MESSAGES, Submission
from app.services import curriculum, progress
from app.services.curriculum import LessonView

router = APIRouter(tags=["progress"], include_in_schema=False)

FormText = Annotated[str, Form()]


async def get_lesson(session: AsyncSession, slug: str) -> LessonView:
    view = await curriculum.find_lesson(session, slug)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return view


async def get_project(session: AsyncSession, slug: str) -> LessonView:
    view = await get_lesson(session, slug)
    if not view.lesson.is_project:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return view


def back_to_lesson(view: LessonView) -> Response:
    return RedirectResponse(f"/lessons/{view.lesson.slug}", status.HTTP_303_SEE_OTHER)


@router.get("/dashboard")
async def dashboard(request: Request, session: SessionDep, user: CurrentUserDep) -> Response:
    completed = await progress.completed_lessons(session, user)
    paths = [
        progress.measure_path(path, completed)
        for path in await curriculum.list_paths(session, with_lessons=True)
    ]
    return render(
        request,
        "dashboard.html",
        user,
        started=[path for path in paths if path.overall.completed],
        others=[path for path in paths if not path.overall.completed],
        finished_courses=sum(
            course.is_complete for path in paths for course in path.courses.values()
        ),
        submissions=await progress.list_submissions(session, user),
    )


@router.post("/lessons/{slug}/completion")
async def change_completion(
    slug: Slug,
    request: Request,
    session: SessionDep,
    user: CurrentUserDep,
    completed: Annotated[bool, Form()],
) -> Response:
    """Set the state that was asked for, so that repeated clicks cannot reverse it."""
    view = await get_lesson(session, slug)
    await progress.set_completion(session, user, view.lesson, completed=completed)
    await session.commit()
    if not is_partial(request):
        return back_to_lesson(view)
    return render(
        request,
        "lessons/completion.html",
        user,
        view=view,
        **await progress.course_context(session, user, view.course),
    )


@router.post("/lessons/{slug}/submission")
async def submit_project(
    slug: Slug,
    request: Request,
    session: SessionDep,
    user: CurrentUserDep,
    repo_url: FormText = "",
    notebook_or_demo_url: FormText = "",
    is_public: Annotated[bool, Form()] = False,
) -> Response:
    view = await get_project(session, slug)
    values = {
        "repo_url": repo_url,
        "notebook_or_demo_url": notebook_or_demo_url,
        "is_public": is_public,
    }
    errors: dict[str, str] = {}
    try:
        submission = Submission.model_validate(values)
    except ValidationError as error:
        errors = field_errors(error, FIELD_MESSAGES)
    else:
        await progress.save_submission(session, user, view.lesson, submission)
        await session.commit()
    if not is_partial(request):
        if errors:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT)
        return back_to_lesson(view)
    return render(
        request,
        "lessons/submission.html",
        user,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT if errors else status.HTTP_200_OK,
        view=view,
        submission=await progress.find_submission(session, user, view.lesson),
        values=values if errors else None,
        errors=errors,
    )


@router.get("/lessons/{slug}/solutions")
async def show_solutions(
    slug: Slug,
    request: Request,
    session: SessionDep,
    user: OptionalUserDep,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
) -> Response:
    """List the solutions that learners chose to share."""
    view = await get_project(session, slug)
    solutions, has_more = await progress.list_public_solutions(session, view.lesson, page)
    return render(
        request,
        "lessons/solutions.html",
        user,
        view=view,
        solutions=solutions,
        page=page,
        has_more=has_more,
    )
