"""Photo storage backends. Local disk by default; S3 (or any S3-compatible store) when S3_BUCKET is set."""
import logging
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path

from starlette.concurrency import run_in_threadpool

log = logging.getLogger(__name__)

ALLOWED_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic"}


class Storage(ABC):
    name: str

    @staticmethod
    def make_key(content_type: str) -> str:
        day = datetime.now(timezone.utc).strftime("%Y/%m/%d")
        return f"{day}/{uuid.uuid4().hex}{ALLOWED_TYPES[content_type]}"

    @abstractmethod
    async def save(self, data: bytes, content_type: str) -> str:
        """Persist bytes and return a URL the browser can load."""


class LocalStorage(Storage):
    name = "local"

    def __init__(self, root: str, public_prefix: str) -> None:
        self.root = Path(root)
        self.public_prefix = public_prefix.rstrip("/")

    async def save(self, data: bytes, content_type: str) -> str:
        key = self.make_key(content_type)
        path = self.root / key
        await run_in_threadpool(lambda: (path.parent.mkdir(parents=True, exist_ok=True), path.write_bytes(data)))
        return f"{self.public_prefix}/{key}"


class S3Storage(Storage):
    name = "s3"

    def __init__(self, bucket: str, region: str | None, endpoint_url: str | None,
                 access_key: str | None, secret_key: str | None, public_base_url: str | None) -> None:
        import boto3  # imported lazily: only needed when S3 is configured

        self.bucket = bucket
        self.client = boto3.client(
            "s3", region_name=region, endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key or None, aws_secret_access_key=secret_key or None,
        )
        base = public_base_url or (f"{endpoint_url.rstrip('/')}/{bucket}" if endpoint_url
                                   else f"https://{bucket}.s3.{region or 'us-east-1'}.amazonaws.com")
        self.public_base = base.rstrip("/")

    async def save(self, data: bytes, content_type: str) -> str:
        key = f"aasha/{self.make_key(content_type)}"
        await run_in_threadpool(
            self.client.put_object, Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
        )
        return f"{self.public_base}/{key}"


def build_storage(settings) -> Storage:
    if settings.s3_bucket:
        log.info("photo storage: s3 bucket=%s", settings.s3_bucket)
        return S3Storage(settings.s3_bucket, settings.s3_region, settings.s3_endpoint_url,
                         settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_public_base_url)
    log.info("photo storage: local dir=%s", settings.upload_dir)
    return LocalStorage(settings.upload_dir, "/api/issues/media")
