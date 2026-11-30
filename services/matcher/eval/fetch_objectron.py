"""Adds real two-view pairs from Google's Objectron dataset (C-UDA-1.0) to eval/data.

Each Objectron video is a phone walking around one object in a real room. Two frames far
apart in the video are certainly the same object, seen from different angles: the
earlier frame is the "lost" photo and the later one the "found" photo. Several videos
per category (eight cups, eight shoes) make look-alikes, so a model has to tell objects
apart, not just categories. The selection is deterministic: the first videos of each
category's test index. Frames are shrunk to 480 px; the videos are not kept.

Runs in a throwaway container, because it needs ffmpeg; not run by CI:

    docker run --rm -v "$PWD/services/matcher/eval:/eval" python:3.12.16-slim-trixie \\
      sh -c 'pip install -q imageio-ffmpeg==0.8.1 pillow==13.0.0 \\
             && python /eval/fetch_objectron.py /eval/data'
"""

import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from io import BytesIO
from pathlib import Path

import imageio_ffmpeg
from PIL import Image

BUCKET = "https://storage.googleapis.com/objectron"
LICENCE = "C-UDA-1.0, Objectron (Google), see data/objectron/LICENSE"
CATEGORIES = ["cup", "bottle", "shoe", "camera", "laptop", "book"]
PER_CATEGORY = 8
# Where in the video the two photos come from, as a share of its length.
LOST_AT, FOUND_AT = 0.15, 0.65


def download(url: str, attempts: int = 4) -> bytes:
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                return response.read()
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


def duration(ffmpeg: str, video: Path) -> float:
    out = subprocess.run([ffmpeg, "-i", str(video)], capture_output=True, text=True).stderr
    h, m, s = out.split("Duration: ")[1].split(",")[0].split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def frame(ffmpeg: str, video: Path, at: float) -> Image.Image:
    jpeg = subprocess.run(
        [ffmpeg, "-v", "error", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1",
         "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
        capture_output=True, check=True,
    ).stdout
    image = Image.open(BytesIO(jpeg)).convert("RGB")
    image.thumbnail((480, 480))
    return image


def main(data: Path) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    out = data / "objectron"
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = data / "pairs.json"
    manifest = json.loads(manifest_path.read_text())
    pairs = [p for p in manifest["pairs"] if p.get("kind") != "objectron"]
    for category in CATEGORIES:
        index = download(f"{BUCKET}/v1/index/{category}_annotations_test").decode().split()
        for video_id in index[:PER_CATEGORY]:
            name = video_id.replace("/", "-")
            lost, found = out / f"{name}-lost.jpg", out / f"{name}-found.jpg"
            if not (lost.exists() and found.exists()):
                with tempfile.NamedTemporaryFile(suffix=".MOV") as tmp:
                    tmp.write(download(f"{BUCKET}/videos/{video_id}/video.MOV"))
                    tmp.flush()
                    video = Path(tmp.name)
                    length = duration(ffmpeg, video)
                    frame(ffmpeg, video, length * LOST_AT).save(lost, quality=85)
                    frame(ffmpeg, video, length * FOUND_AT).save(found, quality=85)
            pairs.append({
                "id": f"objectron-{name}",
                "lost": f"objectron/{lost.name}",
                "found": f"objectron/{found.name}",
                "group": category,
                "source": f"Objectron video {video_id}, frames at {LOST_AT:.0%} and {FOUND_AT:.0%}",
                "licence": LICENCE,
                "kind": "objectron",
            })
            print(video_id, flush=True)
    manifest["pairs"] = pairs
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    added = sum(1 for p in pairs if p["kind"] == "objectron")
    print(f"{added} Objectron pairs, {len(pairs)} in total")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
