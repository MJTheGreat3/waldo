"""Upload validation and re-encoding (app.photos.images)."""

import io

import pytest
from PIL import ExifTags, Image

from app.photos import images
from tests.web import image_bytes


def opened(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepts_jpeg_png_and_webp_and_stores_jpeg(fmt):
    result = images.process(image_bytes(fmt, size=(800, 600)))
    full, thumb = opened(result.full), opened(result.thumb)
    assert (full.format, thumb.format) == ("JPEG", "JPEG")
    assert full.mode == "RGB"
    assert full.size == (800, 600) == (result.width, result.height)
    assert thumb.size == (400, 300)


def test_large_photos_are_scaled_down_keeping_their_shape():
    result = images.process(image_bytes(size=(4000, 2000)))
    assert opened(result.full).size == (1600, 800) == (result.width, result.height)
    assert opened(result.thumb).size == (400, 200)


def test_small_photos_are_not_scaled_up():
    result = images.process(image_bytes(size=(300, 120)))
    assert opened(result.full).size == (300, 120)
    assert opened(result.thumb).size == (300, 120)


def test_metadata_is_dropped_and_rotation_applied():
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6  # "rotate 90° clockwise to display"
    exif[ExifTags.Base.Make] = "PhoneCo"
    exif[ExifTags.IFD.GPSInfo] = {1: "N", 2: (12.0, 58.0, 0.0)}
    data = image_bytes(size=(400, 200), exif=exif, icc_profile=b"p" * 200,
                       comment=b"note to self")
    assert opened(data).getexif().get_ifd(ExifTags.IFD.GPSInfo)  # the input has GPS

    result = images.process(data)
    for out in (result.full, result.thumb):
        img = opened(out)
        assert img.size[0] < img.size[1]  # stood upright
        assert dict(img.getexif()) == {}
        assert "icc_profile" not in img.info
        assert "comment" not in img.info
        assert b"PhoneCo" not in out
        assert b"note to self" not in out


@pytest.mark.parametrize(
    ("fmt", "mode", "color"),
    [
        ("PNG", "RGBA", (0, 0, 0, 0)),
        ("PNG", "LA", (0, 0)),
        ("WEBP", "RGBA", (0, 0, 0, 0)),
    ],
)
def test_transparency_becomes_white(fmt, mode, color):
    result = images.process(image_bytes(fmt, size=(200, 200), mode=mode, color=color))
    r, g, b = opened(result.full).getpixel((100, 100))
    assert min(r, g, b) > 250


@pytest.mark.parametrize(
    ("fmt", "mode", "color"),
    [("JPEG", "CMYK", (0, 0, 0, 0)), ("JPEG", "L", 50), ("PNG", "P", 3), ("PNG", "1", 1),
     ("PNG", "I;16", 200)],
)
def test_other_colour_modes_are_converted(fmt, mode, color):
    result = images.process(image_bytes(fmt, size=(200, 200), mode=mode, color=color))
    assert opened(result.full).mode == "RGB"


def gif():
    return image_bytes("GIF", size=(300, 300))


def truncated():
    data = image_bytes(size=(800, 600))
    return data[: len(data) // 2]


def svg():
    return b'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300"></svg>'


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: b"", images.NOT_AN_IMAGE),
        (lambda: b"hello, this is text", images.NOT_AN_IMAGE),
        (svg, images.NOT_AN_IMAGE),
        (gif, images.NOT_AN_IMAGE),
        (lambda: b"%PDF-1.7\n" + b"0" * 500, images.NOT_AN_IMAGE),
        (truncated, images.DAMAGED),
        (lambda: image_bytes(size=(99, 400)), images.TOO_SMALL),
        (lambda: image_bytes(size=(400, 99)), images.TOO_SMALL),
        # A few kilobytes that would decode to 49 megapixels.
        (lambda: image_bytes("PNG", size=(7000, 7000), mode="1", color=0), images.TOO_LARGE),
        (lambda: image_bytes("PNG", size=(12_001, 100), mode="1", color=0), images.TOO_LARGE),
    ],
    ids=["empty", "text", "svg", "gif", "pdf", "truncated", "narrow", "short", "bomb",
         "too-wide"],
)
def test_rejects(make, message):
    with pytest.raises(images.InvalidImage) as exc:
        images.process(make())
    assert str(exc.value) == message


def test_unsupported_formats_are_told_apart_from_bad_images():
    with pytest.raises(images.UnsupportedImage):
        images.process(gif())
    with pytest.raises(images.InvalidImage) as exc:
        images.process(truncated())
    assert not isinstance(exc.value, images.UnsupportedImage)


def test_the_bomb_is_small_on_disk():
    # Guards the test above: the point is a tiny file that claims huge dimensions.
    assert len(image_bytes("PNG", size=(7000, 7000), mode="1", color=0)) < 20_000
