"""Conservative image preprocessing for OCR."""

import math
import re
import hashlib

from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps, ImageFilter

from .exceptions import PDFLimitError

from .ocr_renderer import (
    OCRRenderResult,
    MAX_IMAGE_SIDE,
    MAX_IMAGE_PIXELS,
    MAX_TOTAL_PIXELS,
    MAX_TOTAL_BYTES,
    MAX_OCR_PAGES,
)


DEFAULT_MODE = "grayscale"

SUPPORTED_MODES = frozenset({
    "grayscale",
    "contrast",
    "denoise",
})


@dataclass(slots=True)
class PreparedOCRPage:

    page_number: int
    filename: str

    width: int
    height: int

    page_width: float
    page_height: float

    dpi: float
    scale: float

    mode: str

    byte_size: int
    checksum_sha256: str
    source_checksum_sha256: str


@dataclass(slots=True)
class OCRPreprocessResult:

    filename: str
    mode: str

    pages: list[PreparedOCRPage] = field(
        default_factory=list
    )

    total_pixels: int = 0
    total_bytes: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


def calculate_checksum(path: Path) -> str:

    with path.open("rb") as stream:

        return hashlib.file_digest(
            stream,
            "sha256",
        ).hexdigest()


def validate_mode(mode: str):

    if mode not in SUPPORTED_MODES:

        raise ValueError(
            f"Unsupported preprocessing mode: {mode}"
        )


def validate_dimensions(
    width: int,
    height: int,
):

    if width <= 0 or height <= 0:

        raise ValueError(
            "Invalid image dimensions"
        )

    if (
        width > MAX_IMAGE_SIDE
        or height > MAX_IMAGE_SIDE
        or width * height > MAX_IMAGE_PIXELS
    ):

        raise PDFLimitError(
            "OCR image dimensions exceed limits"
        )


def prepare_image(
    image: Image.Image,
    mode: str = DEFAULT_MODE,
) -> Image.Image:

    validate_mode(mode)

    validate_dimensions(
        image.width,
        image.height,
    )

    prepared = ImageOps.grayscale(
        image
    )

    try:

        if mode == "denoise":

            filtered = prepared.filter(
                ImageFilter.MedianFilter(
                    size=3
                )
            )

            prepared.close()
            prepared = filtered

        if mode in {
            "contrast",
            "denoise",
        }:

            contrasted = ImageOps.autocontrast(
                prepared,
                cutoff=0,
            )

            prepared.close()
            prepared = contrasted

        if prepared.size != image.size:

            raise ValueError(
                "Image geometry changed"
            )

        return prepared

    except Exception:

        prepared.close()
        raise


def preprocess_ocr_pages(
    rendering: OCRRenderResult,
    source_dir: str | Path,
    output_dir: str | Path,
    mode: str = DEFAULT_MODE,
) -> OCRPreprocessResult:

    validate_mode(mode)

    source_dir = Path(source_dir)
    destination = Path(output_dir)

    if not source_dir.is_dir():

        raise FileNotFoundError(
            source_dir
        )

    if len(rendering.pages) > MAX_OCR_PAGES:

        raise PDFLimitError(
            "Too many OCR pages"
        )

    if (
        destination.exists()
        or destination.is_symlink()
    ):

        raise FileExistsError(
            destination
        )

    result = OCRPreprocessResult(
        filename=rendering.filename,
        mode=mode,
        warnings=list(
            rendering.warnings
        ),
    )

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    seen_pages = set()

    source_total_bytes = 0

    with TemporaryDirectory(
        prefix="ocr-preprocess-",
        dir=destination.parent,
    ) as temporary:

        staging = Path(temporary)

        for page in rendering.pages:

            if (
                page.page_number <= 0
                or page.page_number in seen_pages
            ):

                raise ValueError(
                    "Invalid or duplicate page number"
                )

            seen_pages.add(
                page.page_number
            )

            expected_filename = (
                f"page-{page.page_number:04d}.png"
            )

            if (
                not re.fullmatch(
                    r"page-[0-9]+\.png",
                    page.filename,
                )
                or page.filename != expected_filename
            ):

                raise ValueError(
                    "Invalid OCR image filename"
                )

            if not (
                math.isfinite(page.dpi)
                and 0 < page.dpi <= 300.01
                and math.isfinite(page.scale)
                and page.scale > 0
                and math.isfinite(page.page_width)
                and page.page_width > 0
                and math.isfinite(page.page_height)
                and page.page_height > 0
                and abs(
                    page.dpi - page.scale * 72
                ) < 0.01
            ):

                raise ValueError(
                    "Invalid OCR page geometry"
                )

            validate_dimensions(
                page.width,
                page.height,
            )

            pixels = (
                page.width * page.height
            )

            if (
                result.total_pixels + pixels
                > MAX_TOTAL_PIXELS
            ):

                raise PDFLimitError(
                    "OCR total pixel limit exceeded"
                )

            source = (
                source_dir / page.filename
            )

            if (
                source.is_symlink()
                or not source.is_file()
            ):

                raise ValueError(
                    "Invalid OCR source image"
                )

            source_bytes = (
                source.stat().st_size
            )

            if source_bytes != page.byte_size:

                raise ValueError(
                    "OCR source image size mismatch"
                )

            source_total_bytes += source_bytes

            if source_total_bytes > MAX_TOTAL_BYTES:

                raise PDFLimitError(
                    "OCR source byte limit exceeded"
                )

            source_checksum = (
                calculate_checksum(source)
            )

            if (
                source_checksum
                != page.checksum_sha256
            ):

                raise ValueError(
                    "OCR source checksum mismatch"
                )

            with Image.open(source) as image:

                if image.format != "PNG":

                    raise ValueError(
                        "Expected PNG image"
                    )

                if image.mode != "RGB":

                    raise ValueError(
                        "Expected RGB source image"
                    )

                if image.size != (
                    page.width,
                    page.height,
                ):

                    raise ValueError(
                        "OCR image dimensions mismatch"
                    )

                with prepare_image(
                    image,
                    mode,
                ) as prepared:

                    output_path = (
                        staging / page.filename
                    )

                    prepared.save(
                        output_path,
                        format="PNG",
                        dpi=(
                            page.dpi,
                            page.dpi,
                        ),
                        compress_level=6,
                    )

            byte_size = (
                output_path.stat().st_size
            )

            if (
                result.total_bytes + byte_size
                > MAX_TOTAL_BYTES
            ):

                raise PDFLimitError(
                    "OCR prepared byte limit exceeded"
                )

            result.pages.append(
                PreparedOCRPage(
                    page_number=page.page_number,
                    filename=page.filename,
                    width=page.width,
                    height=page.height,
                    page_width=page.page_width,
                    page_height=page.page_height,
                    dpi=page.dpi,
                    scale=page.scale,
                    mode=mode,
                    byte_size=byte_size,
                    checksum_sha256=(
                        calculate_checksum(
                            output_path
                        )
                    ),
                    source_checksum_sha256=(
                        source_checksum
                    ),
                )
            )

            result.total_pixels += pixels
            result.total_bytes += byte_size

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
