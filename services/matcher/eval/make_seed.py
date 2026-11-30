"""Builds the seed evaluation set from scikit-image's CC0 and public-domain samples.

Each object gets a "lost" photo (the sample, shrunk) and a "found" photo of the same
object taken differently (closer, tilted, other light, a worse camera). They stand in
until real pairs are photographed; see eval/README.md. Not run by CI:

    docker run --rm -v "$PWD/services/matcher/eval/data:/out" \
      -v "$PWD/services/matcher/eval:/eval:ro" python:3.12.16-slim-trixie sh -c \
      'pip install -q scikit-image pillow==13.0.0 && python /eval/make_seed.py /out'
"""

import json
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps
from skimage import data

# name: (sample, licence)
OBJECTS = {
    "cat": ("chelsea", "CC0, Stefan van der Walt"),
    "coffee": ("coffee", "CC0, Rachel Michetti"),
    "rocket": ("rocket", "Public domain, SpaceX"),
    "astronaut": ("astronaut", "Public domain, NASA"),
    "coins": ("coins", "No known copyright restrictions"),
    "camera": ("camera", "CC0, Lav Varshney"),
    "brick": ("brick", "CC0, CC0Textures"),
    "gravel": ("gravel", "CC0, CC0Textures"),
}


def jpeg(image: Image.Image, quality: int) -> Image.Image:
    out = BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality)
    return Image.open(BytesIO(out.getvalue()))


def found_photo(i: int, image: Image.Image) -> Image.Image:
    """A second photo of the same thing; each object gets a different change."""
    w, h = image.size
    changes = [
        lambda im: im.crop((w // 6, h // 8, w * 5 // 6, h * 7 // 8)).rotate(
            8, expand=True, fillcolor=(235, 235, 235)
        ),
        lambda im: ImageEnhance.Brightness(im).enhance(0.65),
        lambda im: jpeg(im.resize((w // 2, h // 2)), 45),
        lambda im: ImageOps.mirror(im).crop((0, h // 10, w * 9 // 10, h)),
        lambda im: ImageEnhance.Brightness(
            im.rotate(-12, expand=True, fillcolor=(30, 30, 30))
        ).enhance(1.25),
    ]
    return changes[i % len(changes)](image)


def main(out: Path) -> None:
    pairs = []
    for i, (name, (sample, licence)) in enumerate(OBJECTS.items()):
        image = Image.fromarray(getattr(data, sample)()).convert("RGB")
        image.thumbnail((480, 480))
        image.save(out / f"{name}-lost.jpg", quality=88)
        found_photo(i, image).save(out / f"{name}-found.jpg", quality=85)
        pairs.append({"id": name, "lost": f"{name}-lost.jpg", "found": f"{name}-found.jpg",
                      "source": f"skimage.data.{sample}", "licence": licence, "kind": "seed"})
    (out / "pairs.json").write_text(json.dumps({"pairs": pairs}, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
