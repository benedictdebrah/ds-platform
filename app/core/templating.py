"""Server-rendered pages."""

from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.models import User

_templates = Jinja2Templates(directory=Path(__file__).parents[1] / "templates")


def render(
    request: Request,
    template: str,
    user: User | None,
    *,
    status_code: int = 200,
    **context: object,
) -> HTMLResponse:
    """Render a template. Pages differ for each visitor, so they are never cached."""
    return _templates.TemplateResponse(
        request,
        template,
        {"user": user, "status_code": status_code, **context},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )
