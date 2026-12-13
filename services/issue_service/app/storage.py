"""Photo storage backends. Local disk by default; S3 (or any S3-compatible store) when S3_BUCKET is set.

Photos are content-addressed: the key is the sha256 of the normalised JPEG, so the same photo uploaded twice is
stored once, a stored object never changes (it can be cached for a year), and keys can't be guessed or collide.
Each photo has a master and a 480 px thumbnail next to it (`<sha>.jpg`, `<sha>_480.jpg`).
"""
import logging
import os
import re
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path

from starlette.concurrency import run_in_threadpool

log = logging.getLogger(__name__)

IMMUTABLE = "public, max-age=31536000, immutable"
_KEY = re.compile(r"^photos/[0-9a-f]{2}/[0-9a-f]{64}(_480)?\.jpg$")
# Keys written before content addressing (date/uuid paths); still served and accepted on existing issues.
_LEGACY_KEY = re.compile(r"^\d{4}/\d{2}/\d{2}/[0-9a-f]{32}\.(jpg|png|webp|heic)$")


def photo_key(digest: str, thumb: bool = False) -> str:
    return f"photos/{digest[:2]}/{digest}{'_480' if thumb else ''}.jpg"


def thumb_url(url: str | None) -> str | None:
    """The 480 px rendition of a stored photo URL (or the URL itself for older photos without one)."""
    if url and re.search(r"/photos/[0-9a-f]{2}/[0-9a-f]{64}\.jpg$", url):
        return url[:-4] + "_480.jpg"
    return url


class Storage(ABC):
    name: str
    public_base: str

    def owns(self, url: str) -> bool:
        """True only for URLs this store handed out: complaints can't point at outside images."""
        prefix = self.public_base + "/"
        if not url.startswith(prefix):
            return False
        key = url[len(prefix):]
        return bool(_KEY.match(key) or _LEGACY_KEY.match(key))

    def url_for(self, key: str) -> str:
        return f"{self.public_base}/{key}"

    async def save_photo(self, digest: str, full: bytes, thumb: bytes) -> tuple[str, str]:
        """Store master + thumbnail (skipped when already present) and return their URLs."""
        for key, data in ((photo_key(digest), full), (photo_key(digest, True), thumb)):
            if not await self.exists(key):
                await self.put(key, data)
        return self.url_for(photo_key(digest)), self.url_for(photo_key(digest, True))

    @abstractmethod
    async def exists(self, key: str) -> bool: ...

    @abstractmethod
    async def put(self, key: str, data: bytes) -> None: ...


class LocalStorage(Storage):
    name = "local"

    def __init__(self, root: str, public_prefix: str) -> None:
        self.root = Path(root)
        self.public_base = public_prefix.rstrip("/")

    async def exists(self, key: str) -> bool:
        return await run_in_threadpool((self.root / key).is_file)

    async def put(self, key: str, data: bytes) -> None:
        def write() -> None:
            path = self.root / key
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".upload-")  # atomic: never a half-written photo
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        await run_in_threadpool(write)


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
        self.public_base = f"{base.rstrip('/')}/aasha"

    async def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            await run_in_threadpool(self.client.head_object, Bucket=self.bucket, Key=f"aasha/{key}")
            return True
        except ClientError:
            return False

    async def put(self, key: str, data: bytes) -> None:
        await run_in_threadpool(
            self.client.put_object, Bucket=self.bucket, Key=f"aasha/{key}", Body=data,
            ContentType="image/jpeg", CacheControl=IMMUTABLE, ContentDisposition="inline",
        )


def build_storage(settings) -> Storage:
    if settings.s3_bucket:
        log.info("photo storage: s3 bucket=%s", settings.s3_bucket)
        return S3Storage(settings.s3_bucket, settings.s3_region, settings.s3_endpoint_url,
                         settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_public_base_url)
    log.info("photo storage: local dir=%s", settings.upload_dir)
    return LocalStorage(settings.upload_dir, "/api/issues/media")
