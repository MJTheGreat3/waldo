"""Upload validation and re-encoding (FR-006, ADR-003).

Uploads are never stored as sent. Each one is decoded by Pillow, which only
tries the JPEG, PNG and WebP decoders, so the content decides the type rather
than the file name or the Content-Type header. Pixel limits are checked from the
header before anything is decoded, so a decompression bomb is refused
before it can use the memory. The decoded pixels are then rotated upright
and written out as a fresh JPEG with no metadata at all: no EXIF (so no GPS
position or camera serial), no comments and no ICC profile.
"""

import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

FORMATS = ("JPEG", "PNG", "WEBP")
MIN_SIDE = 100
MAX_SIDE = 12_000
MAX_PIXELS = 40_000_000
# Stored sizes: the long edge of the full photo and of the thumbnail.
FULL_EDGE = 1600
THUMB_EDGE = 400
QUALITY = 85
TOO_LARGE = "The image is too large. Use one under 40 megapixels."
TOO_SMALL = f"The image is too small. Use one at least {MIN_SIDE} pixels on each side."
NOT_AN_IMAGE = "Upload a JPEG, PNG or WebP photo."
DAMAGED = "The image file is damaged or incomplete."

# Pillow warns above this and refuses at twice it. The explicit check in
# process() comes first; this is the backstop for anything it misses.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class InvalidImage(ValueError):
    """The upload is not an image we accept. The message is safe to show."""


class UnsupportedImage(InvalidImage):
    """Not a JPEG, PNG or WebP at all, as opposed to a bad one (SRS: 415)."""


@dataclass(frozen=True)
class Processed:
    full: bytes
    thumb: bytes
    width: int
    height: int


def _flatten(image: Image.Image) -> Image.Image:
    """RGB pixels in a new image, so nothing from the original's info carries over.
    Transparent areas become white rather than black."""
    rgba = image.convert("RGBA")
    clean = Image.new("RGB", rgba.size, (255, 255, 255))
    clean.paste(rgba, mask=rgba.getchannel("A"))
    return clean


def _jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()


def process(data: bytes) -> Processed:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data), formats=FORMATS)
            width, height = image.size
            if width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
                raise InvalidImage(TOO_LARGE)
            if min(width, height) < MIN_SIDE:
                raise InvalidImage(TOO_SMALL)
            # Decode every pixel now: truncated or corrupt files fail here.
            image.load()
    except InvalidImage:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise InvalidImage(TOO_LARGE) from None
    except UnidentifiedImageError:
        raise UnsupportedImage(NOT_AN_IMAGE) from None
    except (OSError, SyntaxError, ValueError):
        raise InvalidImage(DAMAGED) from None

    # Phones store "rotate me" in EXIF; apply it before the EXIF is dropped.
    upright = _flatten(ImageOps.exif_transpose(image))
    image.close()

    full = upright.copy()
    full.thumbnail((FULL_EDGE, FULL_EDGE), Image.Resampling.LANCZOS)
    thumb = upright.copy()
    thumb.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
    return Processed(full=_jpeg(full), thumb=_jpeg(thumb), width=full.width, height=full.height)
