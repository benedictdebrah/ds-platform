"""Signed notifications from the curriculum publishing workflow."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ValidationError

from app.core.auth import SettingsDep
from app.core.database import SessionDep
from app.core.security import verify_webhook
from app.schemas.manifest import describe_validation_error
from app.schemas.publication import PublicationNotice
from app.services.storage import StorageDep
from app.services.sync_service import (
    StorageUnavailableError,
    SyncError,
    SyncResult,
    synchronize,
)

MAX_BODY_BYTES = 16 * 1024

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def verified_notice(
    request: Request,
    settings: SettingsDep,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> PublicationNotice:
    """Authenticate the request before parsing any of it."""
    if settings.webhook_secret is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Curriculum publishing is not configured"
        )

    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Payload is too large")

    secret = settings.webhook_secret.get_secret_value()
    if not verify_webhook(secret, bytes(body), x_hub_signature_256):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")

    try:
        notice = PublicationNotice.model_validate_json(bytes(body))
    except ValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, describe_validation_error(error)
        ) from error
    if notice.repository != settings.curriculum_repository:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Repository is not allowed to publish")
    return notice


class Problem(BaseModel):
    detail: str


# The body is read by hand to check its signature first, so it has to be described here.
DOCUMENTATION: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/json": {"schema": PublicationNotice.model_json_schema()}},
    }
}
RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": Problem, "description": "The signature is missing or wrong"},
    403: {"model": Problem, "description": "The repository is not allowed to publish"},
    413: {"model": Problem, "description": "The payload is too large"},
    422: {"model": Problem, "description": "The payload or published files are invalid"},
    503: {"model": Problem, "description": "Publishing is off, or storage is unreachable"},
}


@router.post("/curriculum", responses=RESPONSES, openapi_extra=DOCUMENTATION)
async def curriculum_published(
    notice: Annotated[PublicationNotice, Depends(verified_notice)],
    session: SessionDep,
    storage: StorageDep,
) -> SyncResult:
    """Apply a published curriculum revision. Repeated and outdated notices change nothing."""
    try:
        return await synchronize(session, storage, notice)
    except StorageUnavailableError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except SyncError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
