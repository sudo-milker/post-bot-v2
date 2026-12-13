import hashlib
import io
import os
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000
FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
PROCESSING_LOCK = threading.BoundedSemaphore(1)


def sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass
class Prepared:
    original: bytes
    rendition: bytes
    thumbnail: bytes
    mime: str
    width: int
    height: int


def prepare(data: bytes):
    with PROCESSING_LOCK:
        return _prepare(data)


def _prepare(data: bytes):
    if not 0 < len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("image_size_invalid")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=list(FORMATS)) as probe:
                fmt = probe.format
                if probe.width * probe.height > MAX_PIXELS or getattr(probe, "n_frames", 1) != 1:
                    raise ValueError("image_pixels_or_animation_invalid")
                probe.verify()
            with Image.open(io.BytesIO(data), formats=list(FORMATS)) as source:
                source.load()
                corrected = ImageOps.exif_transpose(source)
                if not (200 <= corrected.width <= 10000 and 200 <= corrected.height <= 10000):
                    raise ValueError("image_dimensions_invalid")
                # Flatten alpha on white, then create fresh pixel-only images to strip all metadata.
                rgba = corrected.convert("RGBA")
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
                rgb.thumbnail((2048, 2048))
                output = io.BytesIO()
                rgb.save(output, "JPEG", quality=92, optimize=True)
                thumb = rgb.copy()
                thumb.thumbnail((320, 320))
                small = io.BytesIO()
                thumb.save(small, "JPEG", quality=85, optimize=True)
                return Prepared(data, output.getvalue(), small.getvalue(),
                                FORMATS[fmt], rgb.width, rgb.height)
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombWarning,
            Image.DecompressionBombError):
        raise ValueError("image_invalid") from None


def path_for(root: Path, image_id: str, kind: str):
    if kind not in {"original", "rendition", "thumbnail"}:
        raise ValueError("invalid_image_kind")
    # IDs originate internally; still validate before filesystem access.
    from uuid import UUID
    if str(UUID(image_id)) != image_id:
        raise ValueError("invalid_image_id")
    path = root / image_id / kind
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("invalid_media_path")
    return path


def store_files(root: Path, image_id: str, prepared: Prepared):
    folder = root / image_id
    folder.mkdir(mode=0o700)
    for kind in ["original", "rendition", "thumbnail"]:
        target = path_for(root, image_id, kind)
        temporary = folder / ("." + str(uuid4()))
        with temporary.open("xb") as f:
            f.write(getattr(prepared, kind))
            f.flush()
            os.fsync(f.fileno())
        temporary.replace(target)


def verified_bytes(root, image, kind):
    try:
        p = path_for(root, image["id"], kind)
        expected_size = image[{"original": "original_bytes", "rendition": "rendition_bytes",
                               "thumbnail": "thumbnail_bytes"}[kind]]
        if not p.is_file() or p.stat().st_size != expected_size:
            return None
        data = p.read_bytes()
        checksum = image["source_sha256" if kind == "original" else kind + "_sha256"]
        return data if sha(data) == checksum else None
    except (OSError, ValueError):
        return None
