"""Photo intake: every upload is decoded and re-encoded; only clean JPEGs without metadata are stored, and
reports only accept photo URLs that the upload endpoint handed out."""
import io

from PIL import Image

from app import images, main

UPLOAD = "/api/issues/uploads"


def _image(fmt="JPEG", size=(1200, 800), mode="RGB", exif=None) -> bytes:
    img = Image.new(mode, size, (200, 60, 40) if mode == "RGB" else (200, 60, 40, 120))
    out = io.BytesIO()
    kwargs = {"exif": exif} if exif is not None else {}
    img.save(out, format=fmt, **kwargs)
    return out.getvalue()


def _exif_with_gps_and_rotation() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6                      # Orientation: rotate 90° clockwise to display
    exif[0x010F] = "PhoneMaker"           # camera make
    exif[0x8825] = {1: "N", 2: (12.0, 54.0, 30.0), 3: "E", 4: (77.0, 29.0, 10.0)}  # GPS
    return exif.tobytes()


async def _upload(citizen, data: bytes, name="p.jpg", ctype="image/jpeg"):
    c = citizen("kavya")
    return await c.client.post(UPLOAD, files={"file": (name, data, ctype)}, headers=c.headers)


async def test_photo_is_reencoded_upright_without_metadata(citizen):
    r = await _upload(citizen, _image(size=(1200, 800), exif=_exif_with_gps_and_rotation()))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"].endswith(".jpg") and body["thumb_url"].endswith("_480.jpg")
    stored = Image.open(f"{main.settings.upload_dir}/{body['url'].removeprefix('/api/issues/media/')}")
    assert stored.format == "JPEG"
    assert stored.size == (800, 1200) == (body["width"], body["height"])   # orientation applied
    assert not stored.getexif() and "exif" not in stored.info              # GPS, camera: gone
    thumb = Image.open(f"{main.settings.upload_dir}/{body['thumb_url'].removeprefix('/api/issues/media/')}")
    assert max(thumb.size) == 480


async def test_formats_are_detected_from_content_not_the_label(citizen):
    png = await _upload(citizen, _image("PNG", mode="RGBA"), name="x.png", ctype="image/png")
    assert png.status_code == 200 and png.json()["url"].endswith(".jpg")   # transparency flattened to JPEG
    webp = await _upload(citizen, _image("WEBP"), name="x.webp", ctype="image/webp")
    assert webp.status_code == 200
    # a script or HTML page labelled as an image is refused
    for data in (b"<html><script>alert(1)</script></html>", b"\x89PNG\r\n\x1a\n" + b"not really a png" * 10,
                 b"GIF89a" + b"\x00" * 200):
        bad = await _upload(citizen, data, name="x.png", ctype="image/png")
        assert bad.status_code == 415, data[:10]
    gif = await _upload(citizen, _image("GIF", mode="RGB"), name="x.gif", ctype="image/gif")
    assert gif.status_code == 415


async def test_oversized_and_tiny_images_are_refused(citizen, monkeypatch):
    monkeypatch.setattr(main.settings, "max_image_megapixels", 1)          # 1 MP for the test
    big = await _upload(citizen, _image(size=(1500, 1000)))
    assert big.status_code == 415 and "too large" in big.json()["detail"]
    tiny = await _upload(citizen, _image(size=(20, 20)))
    assert tiny.status_code == 415 and "too small" in tiny.json()["detail"]
    monkeypatch.setattr(main.settings, "max_upload_mb", 0)
    assert (await _upload(citizen, _image())).status_code == 413


async def test_large_photos_are_resized_and_identical_ones_stored_once(citizen):
    data = _image(size=(4000, 3000))
    first, again = (await _upload(citizen, data)).json(), (await _upload(citizen, data)).json()
    assert max(first["width"], first["height"]) == images.FULL_SIDE
    assert first["url"] == again["url"]


async def test_reports_only_accept_our_photo_urls(citizen):
    c = citizen("kavya")
    url = (await _upload(citizen, _image())).json()["url"]
    assert (await c.report(photo_url=url)).status_code == 201
    for outside in ("https://tracker.example.com/pixel.jpg", "/api/issues/media/../../etc/passwd",
                    "javascript:alert(1)", "/api/issues/media/photos/ab/evil.html"):
        r = await c.report(photo_url=outside)
        assert r.status_code == 422, outside


async def test_upload_needs_login(client):
    r = await client.post(UPLOAD, files={"file": ("p.jpg", _image(), "image/jpeg")})
    assert r.status_code == 401
