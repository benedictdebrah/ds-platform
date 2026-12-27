"""Application factory. Run with: uvicorn --factory app.main:create_app"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException

from app.core.auth import LoginRequiredError, handle_login_required
from app.core.config import Settings
from app.core.csrf import CrossSiteRequestMiddleware
from app.core.database import Database
from app.core.headers import RevalidatedStaticFiles, SecurityHeadersMiddleware
from app.core.logs import hide_link_tokens
from app.core.templating import SITE_NAME, render
from app.routers import auth, curriculum, email_links, health, progress, support, webhooks
from app.services.content_loader import ContentLoader
from app.services.github import create_github
from app.services.mail import create_mailer
from app.services.storage import create_storage

logger = logging.getLogger(__name__)


async def show_error(request: Request, error: Exception) -> Response:
    """Show browsers an error page. Other clients get JSON."""
    if not isinstance(error, HTTPException):
        raise error
    if "text/html" not in request.headers.get("accept", ""):
        return await http_exception_handler(request, error)
    return render(request, "error.html", None, status_code=error.status_code)


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or Settings()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    hide_link_tokens()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(str(app_settings.database_url))
        app.state.database = database
        try:
            yield
        finally:
            await database.dispose()

    app = FastAPI(
        title=SITE_NAME,
        version="0.1.0",
        lifespan=lifespan,
        # These pages run scripts from another site, which must not reach learners' accounts.
        docs_url=None if app_settings.is_production else "/docs",
        redoc_url=None,
    )
    app.state.settings = app_settings
    app.state.storage = create_storage(app_settings)
    app.state.content = ContentLoader(app.state.storage)
    app.state.github = create_github(app_settings)
    app.state.mailer = create_mailer(app_settings)
    app.add_middleware(CrossSiteRequestMiddleware, origin=app_settings.origin)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_exception_handler(HTTPException, show_error)
    app.add_exception_handler(LoginRequiredError, handle_login_required)
    app.include_router(auth.router)
    app.include_router(curriculum.router)
    app.include_router(email_links.router)
    app.include_router(health.router)
    app.include_router(progress.router)
    app.include_router(support.router)
    app.include_router(webhooks.router)
    if not (app_settings.static_dir / "app.css").is_file():
        logger.warning("Styles are missing. Run: python scripts/build_assets.py")
    app.mount("/static", RevalidatedStaticFiles(app_settings.static_dir, app_settings.origin))
    return app
