import os
import subprocess
from pathlib import Path

from PIL import Image, ImageOps


def make_thumbnail(image: Image.Image, path: Path):
    thumb = image.copy()
    thumb.thumbnail((384, 384), Image.Resampling.LANCZOS)
    thumb.save(path, "WEBP", quality=80)


def save_image(stream, target: Path, thumbnail: Path):
    with Image.open(stream) as original:
        image = ImageOps.exif_transpose(original).convert("RGBA")
        image.save(target, "PNG")
        make_thumbnail(image, thumbnail)
        return image.size


def video_preview(video: Path, last_frame: Path, thumbnail: Path):
    """Decode in presentation order, replacing one PNG until the final frame."""
    subprocess.run([
        os.environ.get("FFMPEG_BINARY", "ffmpeg"), "-nostdin", "-v", "error",
        "-y", "-i", str(video), "-map", "0:v:0", "-fps_mode", "passthrough",
        "-f", "image2", "-update", "1", str(last_frame),
    ], check=True, timeout=300, capture_output=True)
    with Image.open(last_frame) as image:
        make_thumbnail(image, thumbnail)
        return image.size
