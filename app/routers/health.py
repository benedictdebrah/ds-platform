"""Health endpoints for process supervisors and load balancers."""

import logging
from typing import Literal

from asyncpg import PostgresError
from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import DatabaseDep

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]


@router.get("")
async def liveness() -> Liveness:
    """Report that the process is serving requests, without checking dependencies."""
    return Liveness()


@router.get("/ready", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": Readiness}})
async def readiness(database: DatabaseDep, response: Response) -> Readiness:
    """Report whether the application can reach its database."""
    try:
        await database.ping()
    except (SQLAlchemyError, PostgresError, OSError) as error:
        # TimeoutError is an OSError. Log the type only: messages can contain credentials.
        logger.warning("Database readiness check failed: %s", type(error).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return Readiness(status="unavailable", database="unavailable")
    return Readiness(status="ok", database="ok")
