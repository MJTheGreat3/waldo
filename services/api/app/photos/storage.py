"""Photo bytes in S3-compatible object storage (SeaweedFS, ADR-003).

The bucket is private. Browsers never talk to it: photos are served by the api,
which checks that the viewer may see the listing first (app.photos.routes).
Keys are made from the photo's random id, never from anything the user sent.
"""

import asyncio
import os
import uuid
from functools import lru_cache
from typing import Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


class StorageError(RuntimeError):
    """Object storage could not be reached or refused the request."""


def full_key(photo_id: uuid.UUID) -> str:
    return f"photos/{photo_id}/full.jpg"


def thumb_key(photo_id: uuid.UUID) -> str:
    return f"photos/{photo_id}/thumb.jpg"


class PhotoStore(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...
    async def get(self, key: str) -> bytes | None: ...
    async def delete(self, keys: list[str]) -> None: ...


class S3PhotoStore:
    """boto3 is synchronous, so each call runs on a worker thread."""

    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str):
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="us-east-1",
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=3,
                read_timeout=10,
                retries={"max_attempts": 2, "mode": "standard"},
                # Newer boto3 adds CRC checksums by default; SeaweedFS does not need them.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    async def put(self, key: str, data: bytes) -> None:
        try:
            await asyncio.to_thread(
                self.client.put_object,
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType="image/jpeg",
            )
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(str(exc)) from exc

    async def get(self, key: str) -> bytes | None:
        def read() -> bytes | None:
            try:
                response = self.client.get_object(Bucket=self.bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                    return None
                raise
            with response["Body"] as body:
                return body.read()

        try:
            return await asyncio.to_thread(read)
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(str(exc)) from exc

    async def delete(self, keys: list[str]) -> None:
        if not keys:
            return
        try:
            await asyncio.to_thread(
                self.client.delete_objects,
                Bucket=self.bucket,
                Delete={"Objects": [{"Key": k} for k in keys], "Quiet": True},
            )
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(str(exc)) from exc


@lru_cache
def _default_store() -> S3PhotoStore:
    return S3PhotoStore(
        endpoint=os.environ["S3_ENDPOINT"],
        bucket=os.environ["S3_BUCKET"],
        access_key=os.environ["S3_ACCESS_KEY"],
        secret_key=os.environ["S3_SECRET_KEY"],
    )


def get_store() -> PhotoStore:
    """FastAPI dependency; tests override it with an in-memory store."""
    return _default_store()
