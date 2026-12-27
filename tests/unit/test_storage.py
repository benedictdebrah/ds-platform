from collections.abc import Iterator
from pathlib import Path
from typing import Any

import boto3
import pytest
from moto.server import ThreadedMotoServer
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr

from app.core.config import Settings
from app.services.storage import (
    ContentNotFoundError,
    LocalStorage,
    S3Storage,
    create_storage,
)


def make_settings(**values: Any) -> Settings:
    return Settings(
        _env_file=None,
        secret_key=SecretStr("test-secret"),
        database_url=PostgresDsn("postgresql+asyncpg://user@localhost/db"),
        **values,
    )


def s3_settings(endpoint: str, bucket: str = "lessons") -> Settings:
    return make_settings(
        storage_endpoint_url=AnyHttpUrl(endpoint),
        storage_access_key_id="key",
        storage_secret_access_key=SecretStr("secret"),
        storage_bucket=bucket,
        storage_region="us-east-1",
    )


async def test_files_are_read_by_key(tmp_path: Path) -> None:
    (tmp_path / "lessons").mkdir()
    (tmp_path / "lessons" / "one.html").write_bytes(b"<p>One</p>")

    assert await LocalStorage(tmp_path).read("lessons/one.html") == b"<p>One</p>"


@pytest.mark.parametrize("key", ["missing.html", "lessons", "../secret.txt"])
async def test_missing_and_outside_files_are_not_found(tmp_path: Path, key: str) -> None:
    root = tmp_path / "content"
    (root / "lessons").mkdir(parents=True)
    (tmp_path / "secret.txt").write_text("secret")

    with pytest.raises(ContentNotFoundError):
        await LocalStorage(root).read(key)


@pytest.fixture(scope="module")
def s3_endpoint() -> Iterator[str]:
    """Run an S3-compatible server holding one lesson."""
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    server.start()
    host, port = server.get_host_and_port()
    endpoint = f"http://{host}:{port}"
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="key",
        aws_secret_access_key="secret",
        region_name="us-east-1",
    )
    client.create_bucket(Bucket="lessons")
    client.put_object(Bucket="lessons", Key="revisions/a/one.html", Body=b"<p>One</p>")
    yield endpoint
    server.stop()


async def test_objects_are_read_from_s3(s3_endpoint: str) -> None:
    storage = create_storage(s3_settings(s3_endpoint))

    assert isinstance(storage, S3Storage)
    assert await storage.read("revisions/a/one.html") == b"<p>One</p>"
    with pytest.raises(ContentNotFoundError):
        await storage.read("revisions/a/missing.html")


async def test_s3_problems_are_not_mistaken_for_missing_content(s3_endpoint: str) -> None:
    with pytest.raises(OSError, match="NoSuchBucket"):
        await create_storage(s3_settings(s3_endpoint, bucket="other")).read("one.html")


async def test_unreachable_s3_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)

    with pytest.raises(OSError, match="could not be reached"):
        await create_storage(s3_settings("http://127.0.0.1:1")).read("one.html")


def test_local_storage_is_the_default() -> None:
    assert isinstance(create_storage(make_settings()), LocalStorage)
