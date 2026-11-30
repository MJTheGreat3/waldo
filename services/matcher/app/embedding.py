"""Image decoding, preprocessing and embedding for the DINOv2 model.

Preprocessing follows the model's own image processor (manifest.json): resize
the shortest edge with bicubic sampling, centre crop, scale to 0..1 and
normalise with the ImageNet mean and std.
"""

from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

# Same formats the api accepts and re-encodes to.
FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_PIXELS = 40_000_000


class ImageError(ValueError):
    """The bytes are not an image the matcher can use."""


def decode(data: bytes) -> Image.Image:
    """Opens an image, refusing other formats and oversized ones before decoding them."""
    try:
        image = Image.open(BytesIO(data))
    except Exception as exc:
        raise ImageError("Not an image.") from exc
    if image.format not in FORMATS:
        raise ImageError(f"Unsupported image format: {image.format}.")
    width, height = image.size
    if width * height > MAX_PIXELS:
        raise ImageError("The image has too many pixels.")
    try:
        image.load()
    except Exception as exc:
        raise ImageError("The image is damaged or truncated.") from exc
    # Phone photos are often stored sideways with an orientation tag.
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        # Transparent areas become white, as a viewer would show them.
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image.convert("RGBA"), mask=image.convert("RGBA").getchannel("A"))
        return background
    return image.convert("RGB")


def preprocess(image: Image.Image, config: dict) -> np.ndarray:
    """An RGB image as a (1, 3, crop, crop) float32 batch."""
    shortest = config["resize_shortest_edge"]
    crop = config["center_crop"]
    width, height = image.size
    scale = shortest / min(width, height)
    size = (max(shortest, round(width * scale)), max(shortest, round(height * scale)))
    image = image.resize(size, Image.Resampling.BICUBIC)
    left = (size[0] - crop) // 2
    top = (size[1] - crop) // 2
    image = image.crop((left, top, left + crop, top + crop))
    pixels = np.asarray(image, dtype=np.float32) / 255.0
    mean = np.asarray(config["mean"], dtype=np.float32)
    std = np.asarray(config["std"], dtype=np.float32)
    return ((pixels - mean) / std).transpose(2, 0, 1)[np.newaxis]


def embed(session, image: Image.Image, config: dict) -> np.ndarray:
    """The image's CLS embedding, L2-normalised, so a dot product is cosine similarity."""
    (hidden,) = session.run(["last_hidden_state"], {"pixel_values": preprocess(image, config)})
    vector = hidden[0, 0].astype(np.float32)
    return vector / np.linalg.norm(vector)
