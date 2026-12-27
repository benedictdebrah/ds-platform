"""Signed notifications from the curriculum publishing workflow."""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import ValidationError

from app.core.config import Settings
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
    request: Request, x_hub_signature_256: Annotated[str | None, Header()] = None
) -> PublicationNotice:
    """Authenticate the request before parsing any of it."""
    settings = cast(Settings, request.app.state.settings)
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


@router.post("/curriculum")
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
