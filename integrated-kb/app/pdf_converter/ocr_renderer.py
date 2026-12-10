"""Bounded PDF page rendering for local OCR."""

import math
import hashlib

from pathlib import Path
from dataclasses import dataclass, field
from tempfile import TemporaryDirectory

import pypdfium2 as pdfium

from .extractor import extract_document
from .page_classifier import classify_document
from .exceptions import PDFLimitError


TARGET_DPI = 300

MAX_IMAGE_SIDE = 5000
MAX_IMAGE_PIXELS = 20_000_000

MAX_OCR_PAGES = 50
MAX_TOTAL_PIXELS = 200_000_000
MAX_TOTAL_BYTES = 200 * 1024 * 1024


@dataclass(slots=True)
class RenderedOCRPage:

    page_number: int
    filename: str

    width: int
    height: int

    page_width: float
    page_height: float

    dpi: float
    scale: float

    byte_size: int
    checksum_sha256: str


@dataclass(slots=True)
class OCRRenderResult:

    filename: str

    pages: list[RenderedOCRPage] = field(
        default_factory=list
    )

    total_pixels: int = 0
    total_bytes: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


def calculate_render_scale(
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
            "Invalid PDF page dimensions"
        )

    area = width * height

    if not math.isfinite(area) or area <= 0:

        raise ValueError(
            "Invalid PDF page area"
        )

    scale = min(
        TARGET_DPI / 72,
        MAX_IMAGE_SIDE / width,
        MAX_IMAGE_SIDE / height,
        math.sqrt(
            MAX_IMAGE_PIXELS / area
        ),
    )

    # PDFium rounds rendered dimensions
    # to whole pixels.
    for _ in range(100):

        pixel_width = math.ceil(
            width * scale
        )

        pixel_height = math.ceil(
            height * scale
        )

        if (
            pixel_width <= MAX_IMAGE_SIDE
            and pixel_height <= MAX_IMAGE_SIDE
            and pixel_width * pixel_height
                <= MAX_IMAGE_PIXELS
        ):

            return scale

        scale *= 0.999

    raise PDFLimitError(
        "Cannot calculate safe render scale"
    )


def render_ocr_pages(
    source: str | Path,
    output_dir: str | Path,
) -> OCRRenderResult:

    source = Path(source)
    destination = Path(output_dir)

    document = extract_document(source)

    classifications = classify_document(
        document
    )

    selected = [
        item.page_number
        for item in classifications
        if item.requires_ocr
    ]

    if len(selected) > MAX_OCR_PAGES:

        raise PDFLimitError(
            "Too many OCR pages"
        )

    result = OCRRenderResult(
        filename=document.filename
    )

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if (
        destination.exists()
        or destination.is_symlink()
    ):

        raise FileExistsError(destination)

    # Keep incomplete results in a temporary
    # directory until rendering succeeds.

    with TemporaryDirectory(
        prefix="ocr-render-",
        dir=destination.parent,
    ) as temporary:

        staging = Path(temporary)

        if selected:

            pdf = pdfium.PdfDocument(source)

            try:

                if len(pdf) != document.page_count:

                    raise ValueError(
                        "PDF page count mismatch"
                    )

                for number in selected:

                    page = pdf[number - 1]

                    try:

                        width, height = (
                            page.get_size()
                        )

                        original = (
                            document.pages[number - 1]
                        )

                        if (
                            abs(width - original.width) > 1
                            or abs(height - original.height) > 1
                        ):

                            raise ValueError(
                                "PDF page geometry mismatch"
                            )

                        scale = calculate_render_scale(
                            width,
                            height,
                        )

                        estimated_pixels = (
                            math.ceil(width * scale)
                            * math.ceil(height * scale)
                        )

                        if (
                            result.total_pixels
                            + estimated_pixels
                            > MAX_TOTAL_PIXELS
                        ):

                            raise PDFLimitError(
                                "OCR total pixel limit exceeded"
                            )

                        bitmap = page.render(
                            scale=scale,
                        )

                        try:

                            with bitmap.to_pil().convert(
                                "RGB"
                            ) as image:

                                pixel_width = image.width
                                pixel_height = image.height

                                pixels = (
                                    pixel_width
                                    * pixel_height
                                )

                                if (
                                    pixel_width > MAX_IMAGE_SIDE
                                    or pixel_height > MAX_IMAGE_SIDE
                                    or pixels > MAX_IMAGE_PIXELS
                                    or result.total_pixels + pixels
                                        > MAX_TOTAL_PIXELS
                                ):

                                    raise PDFLimitError(
                                        "Rendered image exceeds limits"
                                    )

                                filename = (
                                    f"page-{number:04d}.png"
                                )

                                path = staging / filename

                                dpi = scale * 72

                                image.save(
                                    path,
                                    format="PNG",
                                    dpi=(dpi, dpi),
                                )

                                byte_size = (
                                    path.stat().st_size
                                )

                                if (
                                    result.total_bytes
                                    + byte_size
                                    > MAX_TOTAL_BYTES
                                ):

                                    raise PDFLimitError(
                                        "OCR image byte limit exceeded"
                                    )

                                with path.open("rb") as stream:

                                    checksum = hashlib.file_digest(
                                        stream,
                                        "sha256",
                                    ).hexdigest()

                                result.pages.append(
                                    RenderedOCRPage(
                                        page_number=number,
                                        filename=filename,
                                        width=pixel_width,
                                        height=pixel_height,
                                        page_width=width,
                                        page_height=height,
                                        dpi=dpi,
                                        scale=scale,
                                        byte_size=byte_size,
                                        checksum_sha256=checksum,
                                    )
                                )

                                result.total_pixels += pixels
                                result.total_bytes += byte_size

                                if dpi < TARGET_DPI - 0.01:

                                    result.warnings.append(
                                        f"Page {number}: "
                                        f"OCR resolution reduced "
                                        f"to {dpi:.1f} DPI"
                                    )

                        finally:

                            bitmap.close()

                    finally:

                        page.close()

            finally:

                pdf.close()

        destination.mkdir(
            mode=0o700,
            exist_ok=False,
        )

        try:

            for path in staging.iterdir():

                path.rename(
                    destination / path.name
                )

        except Exception:

            for path in destination.iterdir():

                path.unlink()

            destination.rmdir()

            raise

    return result
