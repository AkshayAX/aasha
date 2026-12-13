"""Photo intake: decode, normalise and re-encode every uploaded image.

Nothing a client sends is stored as-is. The upload is decoded with Pillow (JPEG, PNG, WebP, HEIC/HEIF), turned
upright using its EXIF orientation, flattened to RGB and written out again as a fresh JPEG. Re-encoding means:

* only pixels survive: EXIF / XMP / IPTC metadata (GPS position, camera, timestamps) and anything appended to
  the file (scripts, archives, polyglot payloads) are gone;
* a file that merely claims to be an image is rejected, whatever its name or Content-Type says;
* storage stays small: a 1600 px master and a 480 px thumbnail, both progressive JPEG.

Decoding is CPU- and memory-bound, so callers run `process` in a worker thread and bound concurrency.
"""
from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

try:  # iPhones save HEIC; browsers usually convert before upload, the server still accepts it
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF = True
except ImportError:  # pragma: no cover - optional at import time, required in the image
    HEIF = False

ACCEPTED_FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "HEIC", "MPO"}  # MPO: multi-picture JPEG from some phones
MAX_PIXELS = 40_000_000       # 40 MP: well above any phone camera, far below a decompression bomb
MIN_SIDE = 64                 # smaller than this isn't a useful photo of a street problem
FULL_SIDE = 1600
THUMB_SIDE = 480
FULL_QUALITY = 80
THUMB_QUALITY = 72


class ImageRejected(ValueError):
    """The upload is not an acceptable photo; the message is safe to show to the user."""


@dataclass(frozen=True)
class Processed:
    full: bytes
    thumb: bytes
    width: int
    height: int
    digest: str  # sha256 of the normalised master: identical photos share one stored copy


def _encode(img: Image.Image, side: int, quality: int) -> bytes:
    copy = img.copy()
    copy.thumbnail((side, side), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    # no exif= / icc_profile= arguments: the new file carries no metadata at all
    copy.save(out, format="JPEG", quality=quality, optimize=True, progressive=True)
    copy.close()
    return out.getvalue()


def process(data: bytes, max_pixels: int = MAX_PIXELS) -> Processed:
    """Validate and re-encode one uploaded photo. Raises ImageRejected for anything that isn't a usable photo."""
    if not data:
        raise ImageRejected("The file is empty.")
    img = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)  # treat "suspiciously large" as fatal
            img = Image.open(io.BytesIO(data))
            if img.format not in ACCEPTED_FORMATS:
                raise ImageRejected("Please upload a JPEG, PNG, WebP or HEIC photo.")
            w, h = img.size  # header only: check before decoding any pixels
            if w * h > max_pixels:
                raise ImageRejected("This image is too large. Please send a normal phone photo.")
            if min(w, h) < MIN_SIDE:
                raise ImageRejected("This image is too small to show the problem.")
            img.seek(0)   # animated / multi-frame files: the first frame only
            img.load()    # full decode: truncated or corrupt files fail here
            upright = ImageOps.exif_transpose(img)
            if upright is not img:
                img.close()
                img = upright
            if img.mode in ("RGBA", "LA", "P"):  # transparency: flatten onto white
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                rgba.close()
                img.close()
                img = flat
            elif img.mode != "RGB":
                converted = img.convert("RGB")
                img.close()
                img = converted
            full = _encode(img, FULL_SIDE, FULL_QUALITY)
            thumb = _encode(img, THUMB_SIDE, THUMB_QUALITY)
            ow, oh = img.size
            scale = min(1.0, FULL_SIDE / max(ow, oh))
            return Processed(full=full, thumb=thumb, width=round(ow * scale), height=round(oh * scale),
                             digest=hashlib.sha256(full).hexdigest())
    except ImageRejected:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageRejected("This image is too large. Please send a normal phone photo.") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError):
        raise ImageRejected("This file isn't a photo we can read. Please upload a JPEG, PNG, WebP or HEIC photo.") \
            from None
    finally:
        if img is not None:
            img.close()
