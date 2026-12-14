"""Bottle photos (#11): turn a phone upload into a web-sized photo and a thumbnail.

Every upload is re-encoded, which:
- applies the camera's EXIF orientation, so portrait phone shots aren't sideways;
- drops all metadata, including the GPS position phones record (often the home);
- caps the full photo at FULL_MAX px on the long side and makes a THUMB_SIZE thumbnail;
- rejects anything Pillow can't read as a JPEG, PNG or WebP image.

No database access here: the form and admin call this and store the results.
"""

import io
import uuid
from dataclasses import dataclass

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_MB = 20
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
FULL_MAX = 2000
THUMB_SIZE = (150, 200)  # portrait, like a bottle; shown at about 42x56 in the list
ALLOWED_FORMATS = {"JPEG", "MPO", "PNG", "WEBP"}  # MPO: multi-picture JPEGs from some phones

UNREADABLE = "That file isn't a photo we can read. Use a JPEG, PNG or WebP image."
TOO_BIG = f"Photos can be up to {MAX_UPLOAD_MB} MB."


class PhotoError(ValueError):
    """The upload isn't a usable photo; the message is safe to show the user."""


@dataclass
class ProcessedPhoto:
    full: ContentFile
    thumb: ContentFile


def _flatten(img: Image.Image) -> Image.Image:
    """RGB for JPEG; transparent areas (PNG/WebP) go white rather than black."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img.convert("RGB")


def _jpeg(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue()


def process_photo(upload) -> ProcessedPhoto:
    """Validate and re-encode an uploaded file. Raises PhotoError with a user message."""
    if upload.size is not None and upload.size > MAX_UPLOAD_BYTES:
        raise PhotoError(TOO_BIG)
    try:
        upload.seek(0)
        with Image.open(upload) as probe:
            fmt = probe.format
            probe.verify()  # catches truncated/corrupt files
        if fmt not in ALLOWED_FORMATS:
            raise PhotoError(UNREADABLE)
        upload.seek(0)
        with Image.open(upload) as img:
            img.load()
            img = _flatten(ImageOps.exif_transpose(img))
    except PhotoError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise PhotoError(UNREADABLE) from exc

    full = img.copy()
    full.thumbnail((FULL_MAX, FULL_MAX), Image.Resampling.LANCZOS)
    thumb = ImageOps.fit(img, THUMB_SIZE, Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    name = uuid.uuid4().hex
    return ProcessedPhoto(
        full=ContentFile(_jpeg(full, 85), name=f"{name}.jpg"),
        thumb=ContentFile(_jpeg(thumb, 80), name=f"{name}-thumb.jpg"),
    )
