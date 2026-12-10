"""Validated storage of converted PDF image assets."""

import hashlib
import io
import os
import re
import stat
import uuid

from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .pdf_converter.images import (
    MAX_IMAGE_SIDE,
    MAX_IMAGE_PIXELS,
    MAX_TOTAL_BYTES,
    MAX_EXTRACTED_IMAGES,
)


PDF_IMAGE_DIR = Path("/srv/kb/uploads/pdf-images")

ASSET_NAME = re.compile(r"[0-9a-f]{64}\.png")
STORAGE_NAME = re.compile(r"[0-9a-f]{32}\.png")
SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class StoredPDFImage:
    id: str
    source_filename: str
    storage_name: str
    width: int
    height: int
    byte_size: int
    checksum_sha256: str
    media_type: str = "image/png"

    @property
    def url(self):
        return "/api/pdf-images/" + self.id


def read_asset(source_dir, asset):

    if not ASSET_NAME.fullmatch(asset.filename):
        raise ValueError("Invalid image asset name")

    if asset.media_type != "image/png":
        raise ValueError("Invalid image media type")

    if not SHA256.fullmatch(asset.checksum_sha256):
        raise ValueError("Invalid image checksum")

    if not 0 < asset.byte_size <= MAX_TOTAL_BYTES:
        raise ValueError("Invalid image size")

    if not (
        0 < asset.width <= MAX_IMAGE_SIDE
        and 0 < asset.height <= MAX_IMAGE_SIDE
        and asset.width * asset.height <= MAX_IMAGE_PIXELS
    ):
        raise ValueError("Invalid image dimensions")

    flags = os.O_RDONLY | os.O_NOFOLLOW
    flags |= getattr(os, "O_NONBLOCK", 0)

    fd = os.open(
        Path(source_dir) / asset.filename,
        flags,
    )

    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())

        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Image is not a regular file")

        if info.st_size != asset.byte_size:
            raise ValueError("Image size mismatch")

        data = source.read(asset.byte_size + 1)

    if len(data) != asset.byte_size:
        raise ValueError("Image size mismatch")

    if hashlib.sha256(data).hexdigest() != asset.checksum_sha256:
        raise ValueError("Image checksum mismatch")

    with Image.open(io.BytesIO(data)) as image:

        if image.format != "PNG":
            raise ValueError("Invalid image format")

        if image.size != (asset.width, asset.height):
            raise ValueError("Image dimensions mismatch")

        if image.mode != "RGB":
            raise ValueError("Invalid image color mode")

        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("Animated image is not allowed")

        image.verify()

    with Image.open(io.BytesIO(data)) as image:
        image.load()

    return data


def store_pdf_images(
    assets,
    source_dir,
    storage_dir=PDF_IMAGE_DIR,
):

    assets = list(assets)

    if len(assets) > MAX_EXTRACTED_IMAGES:
        raise ValueError("Too many image assets")

    if len({a.filename for a in assets}) != len(assets):
        raise ValueError("Duplicate image asset")

    if any(
        not 0 < a.byte_size <= MAX_TOTAL_BYTES
        for a in assets
    ):
        raise ValueError("Invalid image size")

    if sum(a.byte_size for a in assets) > MAX_TOTAL_BYTES:
        raise ValueError("Total image size exceeded")

    destination = Path(storage_dir)

    if destination.is_symlink() or not destination.is_dir():
        raise ValueError("Invalid image storage directory")

    created = []
    stored = []

    try:
        for asset in assets:

            data = read_asset(source_dir, asset)

            image_id = uuid.uuid4()
            storage_name = image_id.hex + ".png"
            target = destination / storage_name

            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | os.O_NOFOLLOW
            )

            fd = os.open(target, flags, 0o640)
            created.append(target)

            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())

            stored.append(
                StoredPDFImage(
                    id=str(image_id),
                    source_filename=asset.filename,
                    storage_name=storage_name,
                    width=asset.width,
                    height=asset.height,
                    byte_size=asset.byte_size,
                    checksum_sha256=asset.checksum_sha256,
                )
            )

    except BaseException:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise

    return stored
