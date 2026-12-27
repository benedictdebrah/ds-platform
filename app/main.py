"""Application factory. Run with: uvicorn --factory app.main:create_app"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings
from app.core.database import Database
from app.routers import health, webhooks
from app.services.storage import create_storage


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or Settings()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(str(app_settings.database_url))
        app.state.database = database
        try:
            yield
        finally:
            await database.dispose()

    app = FastAPI(title="Data Science Learning Platform", version="0.1.0", lifespan=lifespan)
    app.state.settings = app_settings
    app.state.storage = create_storage(app_settings)
    app.include_router(health.router)
    app.include_router(webhooks.router)
    return app
