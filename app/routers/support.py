"""The page that asks for financial support. Hidden until a link is configured."""

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.core.auth import OptionalUserDep, SettingsDep
from app.core.templating import render

router = APIRouter(tags=["support"], include_in_schema=False)


@router.get("/support")
async def show_support(request: Request, user: OptionalUserDep, settings: SettingsDep) -> Response:
    if settings.support_url is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return render(
        request,
        "support.html",
        user,
        support_url=str(settings.support_url),
        support_host=(settings.support_url.host or "").removeprefix("www."),
        curriculum_repository=settings.curriculum_repository,
    )
