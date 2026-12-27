"""Read access to published curriculum files."""

import asyncio
from pathlib import Path
from typing import Annotated, Any, Protocol, cast

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, Request

from app.core.config import Settings

MISSING_CODES = frozenset({"NoSuchKey", "404"})


class ContentNotFoundError(Exception):
    """The requested file does not exist in storage."""


class ContentStorage(Protocol):
    async def read(self, key: str) -> bytes:
        """Return a file's contents, or raise ContentNotFoundError.

        Other failures, such as an unreachable service, raise OSError.
        """
        ...


class LocalStorage:
    """Files below one directory on the local filesystem."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, key)

    def _read(self, key: str) -> bytes:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            raise ContentNotFoundError(key)
        return path.read_bytes()


class S3Storage:
    """Objects in one bucket of an S3-compatible service, such as Cloudflare R2."""

    def __init__(self, client: Any, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, key)

    def _read(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            return cast(bytes, response["Body"].read())
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code")
            if code in MISSING_CODES:
                raise ContentNotFoundError(key) from error
            raise OSError(f"Storage refused the request: {code}") from error
        except BotoCoreError as error:
            raise OSError(f"Storage could not be reached: {type(error).__name__}") from error


def create_storage(settings: Settings) -> ContentStorage:
    if settings.storage_bucket is None or settings.storage_secret_access_key is None:
        return LocalStorage(settings.content_dir)
    client = boto3.client(
        "s3",
        endpoint_url=str(settings.storage_endpoint_url),
        aws_access_key_id=settings.storage_access_key_id,
        aws_secret_access_key=settings.storage_secret_access_key.get_secret_value(),
        region_name=settings.storage_region,
        config=Config(
            connect_timeout=5,
            read_timeout=15,
            retries={"mode": "standard", "max_attempts": 3},
            s3={"addressing_style": "path"},
        ),
    )
    return S3Storage(client, settings.storage_bucket)


def get_storage(request: Request) -> ContentStorage:
    return cast(ContentStorage, request.app.state.storage)


StorageDep = Annotated[ContentStorage, Depends(get_storage)]
