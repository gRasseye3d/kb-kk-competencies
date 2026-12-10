"""Lossless PNG optimization and exact pixel deduplication."""

import hashlib
import io
import re

from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .models import BoundingBox
from .images import (
    ImageExtractionResult,
    MAX_IMAGE_SIDE,
    MAX_IMAGE_PIXELS,
    MAX_TOTAL_BYTES,
)
from .exceptions import PDFLimitError


@dataclass(slots=True)
class OptimizedAsset:
    filename: str
    width: int
    height: int
    byte_size: int
    checksum_sha256: str
    pixel_sha256: str
    media_type: str = "image/png"


@dataclass(slots=True)
class ImagePlacement:
    page_number: int
    image_number: int
    bbox: BoundingBox
    asset_filename: str
    width: int
    height: int


@dataclass(slots=True)
class ImageOptimizationResult:
    filename: str
    assets: list[OptimizedAsset] = field(
        default_factory=list
    )
    placements: list[ImagePlacement] = field(
        default_factory=list
    )
    original_bytes: int = 0
    optimized_bytes: int = 0
    duplicate_count: int = 0
    warnings: list[str] = field(
        default_factory=list
    )

    @property
    def saved_bytes(self) -> int:

        return (
            self.original_bytes
            - self.optimized_bytes
        )


def sha256_bytes(data: bytes) -> str:

    return hashlib.sha256(data).hexdigest()


def pixel_checksum(image: Image.Image) -> str:

    digest = hashlib.sha256()

    digest.update(
        (
            f"{image.mode}:"
            f"{image.width}x{image.height}:"
        ).encode("ascii")
    )

    digest.update(image.tobytes())

    return digest.hexdigest()


def optimize_document_images(
    extraction: ImageExtractionResult,
    source_dir: str | Path,
    output_dir: str | Path,
) -> ImageOptimizationResult:

    source = Path(source_dir)
    destination = Path(output_dir)

    if not source.is_dir():
        raise ValueError(
            "Source image directory does not exist"
        )

    destination.mkdir(
        parents=True,
        exist_ok=False,
        mode=0o700,
    )

    result = ImageOptimizationResult(
        filename=extraction.filename,
        warnings=list(extraction.warnings),
    )

    known_assets = {}

    for item in extraction.images:

        if not re.fullmatch(
            r"image-[0-9]+\.png",
            item.filename,
        ):
            raise ValueError(
                "Invalid source image filename"
            )

        path = source / item.filename

        if path.is_symlink() or not path.is_file():

            raise ValueError(
                "Invalid source image file"
            )

        file_size = path.stat().st_size

        if (
            file_size != item.byte_size
            or file_size > MAX_TOTAL_BYTES
        ):
            raise ValueError(
                "Source image size mismatch"
            )

        if (
            result.original_bytes + file_size
            > MAX_TOTAL_BYTES
        ):
            raise PDFLimitError(
                "Total source image limit exceeded"
            )

        original_data = path.read_bytes()

        if sha256_bytes(
            original_data
        ) != item.checksum_sha256:

            raise ValueError(
                "Source image checksum mismatch"
            )

        result.original_bytes += len(
            original_data
        )

        with Image.open(
            io.BytesIO(original_data)
        ) as image:

            if image.format != "PNG":
                raise ValueError(
                    "Unexpected image format"
                )

            if image.size != (
                item.width,
                item.height,
            ):
                raise ValueError(
                    "Image dimensions mismatch"
                )

            if (
                image.width > MAX_IMAGE_SIDE
                or image.height > MAX_IMAGE_SIDE
                or image.width * image.height
                    > MAX_IMAGE_PIXELS
            ):
                raise PDFLimitError(
                    "Image dimensions limit exceeded"
                )

            if image.mode != "RGB":
                raise ValueError(
                    "Unexpected image color mode"
                )

            image.load()

            pixels_hash = pixel_checksum(image)

            asset = known_assets.get(pixels_hash)

            if asset is None:

                buffer = io.BytesIO()

                image.save(
                    buffer,
                    format="PNG",
                    optimize=True,
                    compress_level=9,
                )

                optimized_data = buffer.getvalue()

                if len(optimized_data) >= len(
                    original_data
                ):
                    optimized_data = original_data

                with Image.open(
                    io.BytesIO(optimized_data)
                ) as verification:

                    verification.load()

                    if (
                        verification.mode != image.mode
                        or verification.size != image.size
                        or verification.tobytes()
                            != image.tobytes()
                    ):
                        raise ValueError(
                            "Lossless verification failed"
                        )

                filename = (
                    f"{pixels_hash}.png"
                )

                if (
                    result.optimized_bytes
                    + len(optimized_data)
                    > MAX_TOTAL_BYTES
                ):
                    raise PDFLimitError(
                        "Optimized image limit exceeded"
                    )

                target = destination / filename

                with target.open("xb") as output:

                    output.write(optimized_data)

                asset = OptimizedAsset(
                    filename=filename,
                    width=image.width,
                    height=image.height,
                    byte_size=len(optimized_data),
                    checksum_sha256=sha256_bytes(
                        optimized_data
                    ),
                    pixel_sha256=pixels_hash,
                )

                known_assets[pixels_hash] = asset

                result.assets.append(asset)

                result.optimized_bytes += (
                    asset.byte_size
                )

            else:

                with Image.open(
                    destination / asset.filename
                ) as verification:

                    verification.load()

                    if (
                        verification.mode != image.mode
                        or verification.size != image.size
                        or verification.tobytes()
                            != image.tobytes()
                    ):
                        raise ValueError(
                            "Pixel hash collision"
                        )

                result.duplicate_count += 1

            result.placements.append(
                ImagePlacement(
                    page_number=item.page_number,
                    image_number=item.image_number,
                    bbox=item.bbox,
                    asset_filename=asset.filename,
                    width=asset.width,
                    height=asset.height,
                )
            )

    return result
