"""Extract visible PDF image regions as PNG files."""

import hashlib
import math

from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

from .extractor import extract_document
from .models import BoundingBox
from .exceptions import PDFLimitError


class InvisibleImageRegion(ValueError):
    """Image region has no visible page intersection."""


RENDER_SCALE = 2.0

MAX_IMAGE_SIDE = 4096
MAX_IMAGE_PIXELS = 12_000_000
MAX_TOTAL_PIXELS = 100_000_000
MAX_TOTAL_BYTES = 100 * 1024 * 1024
MAX_EXTRACTED_IMAGES = 500


@dataclass(slots=True)
class ExtractedImage:
    page_number: int
    image_number: int
    bbox: BoundingBox
    filename: str
    width: int
    height: int
    byte_size: int
    checksum_sha256: str
    media_type: str = "image/png"


@dataclass(slots=True)
class ImageExtractionResult:
    filename: str
    skipped_invisible: int = 0
    skipped_invalid: int = 0
    images: list[ExtractedImage] = field(
        default_factory=list
    )
    warnings: list[str] = field(
        default_factory=list
    )


def calculate_scale(
    width: float,
    height: float,
) -> float:

    if not (
        math.isfinite(width)
        and math.isfinite(height)
        and width > 0
        and height > 0
    ):
        raise ValueError(
            "Invalid image dimensions"
        )

    return min(
        RENDER_SCALE,
        MAX_IMAGE_SIDE / width,
        MAX_IMAGE_SIDE / height,
        math.sqrt(
            MAX_IMAGE_PIXELS / (width * height)
        ),
    )


def clip_bbox(
    bbox: BoundingBox,
    page_width: float,
    page_height: float,
) -> BoundingBox:

    values = (
        bbox.x0,
        bbox.top,
        bbox.x1,
        bbox.bottom,
    )

    if not all(
        math.isfinite(value)
        for value in values
    ):
        raise ValueError(
            "Invalid image coordinates"
        )

    if (
        bbox.x1 <= bbox.x0
        or bbox.bottom <= bbox.top
    ):
        raise ValueError(
            "Invalid image region geometry"
        )

    clipped = BoundingBox(
        x0=max(0.0, bbox.x0),
        top=max(0.0, bbox.top),
        x1=min(page_width, bbox.x1),
        bottom=min(page_height, bbox.bottom),
    )

    if (
        clipped.x1 <= clipped.x0
        or clipped.bottom <= clipped.top
    ):
        raise InvisibleImageRegion(
            "Image region outside page"
        )

    return clipped


def extract_document_images(
    source: str | Path,
    output_dir: str | Path,
) -> ImageExtractionResult:

    path = Path(source)
    destination = Path(output_dir)

    document = extract_document(path)

    result = ImageExtractionResult(
        filename=path.name,
    )

    region_count = sum(
        len(page.images)
        for page in document.pages
    )

    if region_count > MAX_EXTRACTED_IMAGES:
        raise PDFLimitError(
            "Image extraction count limit exceeded"
        )

    destination.mkdir(
        parents=True,
        exist_ok=False,
        mode=0o700,
    )

    total_pixels = 0
    total_bytes = 0
    image_number = 0

    pdf = pdfium.PdfDocument(str(path))

    try:

        for page_content in document.pages:

            if not page_content.images:
                continue

            page = pdf[page_content.number - 1]

            try:

                page_width, page_height = (
                    page.get_size()
                )

                if (
                    abs(
                        page_width - page_content.width
                    ) > 1
                    or abs(
                        page_height - page_content.height
                    ) > 1
                ):

                    result.warnings.append(
                        f"Page {page_content.number}: "
                        "incompatible page geometry"
                    )

                    continue

                for region in page_content.images:

                    image_number += 1

                    try:

                        bbox = clip_bbox(
                            region.bbox,
                            page_width,
                            page_height,
                        )

                        width = bbox.x1 - bbox.x0
                        height = bbox.bottom - bbox.top

                        scale = calculate_scale(
                            width,
                            height,
                        )

                    except InvisibleImageRegion:

                        result.skipped_invisible += 1
                        continue

                    except ValueError as error:

                        result.skipped_invalid += 1

                        result.warnings.append(
                            f"Page {page_content.number}, "
                            f"image {image_number}: {error}"
                        )

                        continue

                    estimated_pixels = (
                        (math.ceil(width * scale) + 2)
                        * (math.ceil(height * scale) + 2)
                    )

                    if (
                        total_pixels + estimated_pixels
                        > MAX_TOTAL_PIXELS
                    ):
                        raise PDFLimitError(
                            "Total image pixel limit exceeded"
                        )

                    crop = (
                        bbox.x0,
                        page_height - bbox.bottom,
                        page_width - bbox.x1,
                        bbox.top,
                    )

                    bitmap = page.render(
                        scale=scale,
                        crop=crop,
                    )

                    try:

                        with bitmap.to_pil() as rendered:

                            with rendered.convert(
                                "RGB"
                            ) as image:

                                pixels = (
                                    image.width
                                    * image.height
                                )

                                if (
                                    pixels > MAX_IMAGE_PIXELS
                                    or image.width > MAX_IMAGE_SIDE
                                    or image.height > MAX_IMAGE_SIDE
                                ):
                                    raise PDFLimitError(
                                        "Rendered image limit exceeded"
                                    )

                                filename = (
                                    f"image-{image_number:04d}.png"
                                )

                                target = (
                                    destination / filename
                                )

                                with target.open("xb") as output:

                                    image.save(
                                        output,
                                        format="PNG",
                                    )

                                image_width = image.width
                                image_height = image.height

                    finally:

                        bitmap.close()

                    byte_size = target.stat().st_size

                    if (
                        total_bytes + byte_size
                        > MAX_TOTAL_BYTES
                    ):

                        target.unlink()

                        raise PDFLimitError(
                            "Total image byte limit exceeded"
                        )

                    with target.open("rb") as image_file:

                        checksum = hashlib.file_digest(
                            image_file,
                            "sha256",
                        ).hexdigest()

                    result.images.append(
                        ExtractedImage(
                            page_number=page_content.number,
                            image_number=image_number,
                            bbox=bbox,
                            filename=filename,
                            width=image_width,
                            height=image_height,
                            byte_size=byte_size,
                            checksum_sha256=checksum,
                        )
                    )

                    total_pixels += pixels
                    total_bytes += byte_size

            finally:

                page.close()

    finally:

        pdf.close()

    return result
