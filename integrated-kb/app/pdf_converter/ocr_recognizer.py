"""Local Tesseract OCR with structured word coordinates."""

import csv
import io
import math
import os
import subprocess
import time

from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .models import BoundingBox

from .exceptions import (
    PDFConversionError,
    PDFLimitError,
)

from .ocr_preprocessor import (
    PreparedOCRPage,
    OCRPreprocessResult,
    calculate_checksum,
    validate_dimensions,
)

from .ocr_renderer import (
    MAX_OCR_PAGES,
    MAX_TOTAL_PIXELS,
    MAX_TOTAL_BYTES,
)


TESSERACT_BINARY = "/usr/bin/tesseract"

DEFAULT_LANGUAGE = "rus+eng"

SUPPORTED_LANGUAGES = frozenset({
    "rus",
    "eng",
    "rus+eng",
    "eng+rus",
})

PAGE_TIMEOUT = 30
TOTAL_TIMEOUT = 300

MAX_TSV_BYTES = 10 * 1024 * 1024
MAX_TOTAL_WORDS = 100_000

LOW_CONFIDENCE_THRESHOLD = 60.0

TSV_FIELDS = [
    "level",
    "page_num",
    "block_num",
    "par_num",
    "line_num",
    "word_num",
    "left",
    "top",
    "width",
    "height",
    "conf",
    "text",
]


class OCRRecognitionError(PDFConversionError):
    """OCR recognition or parsing failed."""


@dataclass(slots=True)
class OCRWord:

    text: str
    confidence: float

    page_number: int
    block_number: int
    paragraph_number: int
    line_number: int
    word_number: int

    pixel_bbox: BoundingBox
    bbox: BoundingBox


@dataclass(slots=True)
class RecognizedOCRPage:

    page_number: int
    language: str

    width: int
    height: int

    page_width: float
    page_height: float

    dpi: float

    words: list[OCRWord] = field(
        default_factory=list
    )

    text: str = ""

    mean_confidence: float = 0.0
    low_confidence_words: int = 0

    elapsed_seconds: float = 0.0

    warnings: list[str] = field(
        default_factory=list
    )


@dataclass(slots=True)
class OCRRecognitionResult:

    filename: str
    language: str

    pages: list[RecognizedOCRPage] = field(
        default_factory=list
    )

    total_words: int = 0

    elapsed_seconds: float = 0.0

    warnings: list[str] = field(
        default_factory=list
    )


def validate_language(language: str):

    if language not in SUPPORTED_LANGUAGES:

        raise ValueError(
            "Unsupported OCR language"
        )


def validate_prepared_page(
    page: PreparedOCRPage,
):

    validate_dimensions(
        page.width,
        page.height,
    )

    if page.page_number <= 0:

        raise ValueError(
            "Invalid OCR page number"
        )

    if not (
        math.isfinite(page.page_width)
        and page.page_width > 0
        and math.isfinite(page.page_height)
        and page.page_height > 0
        and math.isfinite(page.dpi)
        and 0 < page.dpi <= 300.01
        and math.isfinite(page.scale)
        and page.scale > 0
        and abs(
            page.dpi - page.scale * 72
        ) < 0.01
    ):

        raise ValueError(
            "Invalid OCR page geometry"
        )

    if (
        abs(
            page.width
            - page.page_width * page.scale
        ) > 1.01
        or abs(
            page.height
            - page.page_height * page.scale
        ) > 1.01
    ):

        raise ValueError(
            "OCR pixel geometry mismatch"
        )


def parse_tsv(
    data: str,
    page: PreparedOCRPage,
    max_words: int = MAX_TOTAL_WORDS,
) -> list[OCRWord]:

    validate_prepared_page(page)

    reader = csv.DictReader(
        io.StringIO(data),
        delimiter="\t",
        quoting=csv.QUOTE_NONE,
    )

    if reader.fieldnames != TSV_FIELDS:

        raise OCRRecognitionError(
            "Invalid Tesseract TSV header"
        )

    words = []

    seen = set()

    for row in reader:

        if (
            None in row
            or any(
                value is None
                for value in row.values()
            )
        ):

            raise OCRRecognitionError(
                "Malformed Tesseract TSV row"
            )

        try:

            level = int(row["level"])

            if level not in range(1, 6):

                raise ValueError(
                    "Invalid TSV level"
                )

            if level != 5:
                continue

            text = row["text"].strip()

            if not text:
                continue

            if len(words) >= max_words:

                raise PDFLimitError(
                    "OCR word limit exceeded"
                )

            tsv_page = int(row["page_num"])

            block = int(row["block_num"])
            paragraph = int(row["par_num"])
            line = int(row["line_num"])
            word = int(row["word_num"])

            left = int(row["left"])
            top = int(row["top"])

            width = int(row["width"])
            height = int(row["height"])

            confidence = float(row["conf"])

            if tsv_page != 1:

                raise ValueError(
                    "Unexpected TSV page number"
                )

            if min(
                block,
                paragraph,
                line,
                word,
            ) <= 0:

                raise ValueError(
                    "Invalid TSV word identifiers"
                )

            identifier = (
                block,
                paragraph,
                line,
                word,
            )

            if identifier in seen:

                raise ValueError(
                    "Duplicate TSV word identifier"
                )

            seen.add(identifier)

            if not (
                math.isfinite(confidence)
                and 0 <= confidence <= 100
            ):

                raise ValueError(
                    "Invalid OCR confidence"
                )

            right = left + width
            bottom = top + height

            if (
                left < 0
                or top < 0
                or width <= 0
                or height <= 0
                or right > page.width
                or bottom > page.height
            ):

                raise ValueError(
                    "Invalid OCR word coordinates"
                )

        except (ValueError, TypeError) as error:

            raise OCRRecognitionError(
                "Invalid Tesseract TSV word"
            ) from error

        pixel_bbox = BoundingBox(
            x0=left,
            top=top,
            x1=right,
            bottom=bottom,
        )

        bbox = BoundingBox(
            x0=left / page.width
                * page.page_width,

            top=top / page.height
                * page.page_height,

            x1=right / page.width
                * page.page_width,

            bottom=bottom / page.height
                * page.page_height,
        )

        words.append(
            OCRWord(
                text=text,
                confidence=confidence,

                page_number=page.page_number,
                block_number=block,
                paragraph_number=paragraph,
                line_number=line,
                word_number=word,

                pixel_bbox=pixel_bbox,
                bbox=bbox,
            )
        )

    return words


def reconstruct_plain_text(
    words: list[OCRWord],
) -> str:

    parts = []

    previous = None

    for word in words:

        current = (
            word.block_number,
            word.paragraph_number,
            word.line_number,
        )

        if previous is not None:

            if current[:2] != previous[:2]:

                parts.append("\n\n")

            elif current != previous:

                parts.append("\n")

            else:

                parts.append(" ")

        parts.append(word.text)

        previous = current

    return "".join(parts)


def recognize_page(
    page: PreparedOCRPage,
    source_dir: str | Path,
    language: str = DEFAULT_LANGUAGE,
    timeout: float = PAGE_TIMEOUT,
    max_words: int = MAX_TOTAL_WORDS,
) -> RecognizedOCRPage:

    validate_language(language)

    validate_prepared_page(page)

    expected_filename = (
        f"page-{page.page_number:04d}.png"
    )

    if page.filename != expected_filename:

        raise ValueError(
            "Invalid OCR image filename"
        )

    source = (
        Path(source_dir)
        / page.filename
    )

    if (
        source.is_symlink()
        or not source.is_file()
    ):

        raise ValueError(
            "Invalid prepared OCR image"
        )

    if source.stat().st_size != page.byte_size:

        raise ValueError(
            "Prepared image size mismatch"
        )

    if page.byte_size > MAX_TOTAL_BYTES:

        raise PDFLimitError(
            "Prepared image byte limit exceeded"
        )

    if (
        calculate_checksum(source)
        != page.checksum_sha256
    ):

        raise ValueError(
            "Prepared image checksum mismatch"
        )

    with Image.open(source) as image:

        if (
            image.format != "PNG"
            or image.mode != "L"
            or image.size != (
                page.width,
                page.height,
            )
        ):

            raise ValueError(
                "Invalid prepared image format"
            )

        image.verify()

    if not (
        math.isfinite(timeout)
        and timeout > 0
    ):

        raise ValueError(
            "Invalid OCR timeout"
        )

    environment = os.environ.copy()

    environment["OMP_THREAD_LIMIT"] = "1"
    environment["LC_ALL"] = "C.UTF-8"

    environment.pop(
        "TESSDATA_PREFIX",
        None,
    )

    command = [
        TESSERACT_BINARY,
        str(source.resolve()),
        "stdout",
        "-l",
        language,
        "--oem",
        "1",
        "--psm",
        "3",
        "--dpi",
        str(max(1, round(page.dpi))),
        "tsv",
    ]

    started = time.monotonic()

    try:

        process = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=min(
                timeout,
                PAGE_TIMEOUT,
            ),
            check=False,
            env=environment,
        )

    except subprocess.TimeoutExpired as error:

        raise OCRRecognitionError(
            f"Page {page.page_number}: OCR timeout"
        ) from error

    except OSError as error:

        raise OCRRecognitionError(
            "Cannot start Tesseract"
        ) from error

    if process.returncode != 0:

        raise OCRRecognitionError(
            f"Page {page.page_number}: "
            f"Tesseract exit code "
            f"{process.returncode}"
        )

    if len(process.stdout) > MAX_TSV_BYTES:

        raise PDFLimitError(
            "OCR TSV output limit exceeded"
        )

    try:

        data = process.stdout.decode(
            "utf-8",
            errors="strict",
        )

    except UnicodeDecodeError as error:

        raise OCRRecognitionError(
            "Invalid OCR output encoding"
        ) from error

    words = parse_tsv(
        data,
        page,
        max_words=max_words,
    )

    text = reconstruct_plain_text(words)

    confidence = (
        sum(
            word.confidence
            for word in words
        ) / len(words)
        if words else 0.0
    )

    low_confidence = sum(
        word.confidence
        < LOW_CONFIDENCE_THRESHOLD
        for word in words
    )

    warnings = []

    if not words:

        warnings.append(
            f"Page {page.page_number}: "
            "OCR returned no text"
        )

    if low_confidence:

        warnings.append(
            f"Page {page.page_number}: "
            f"{low_confidence} low-confidence words"
        )

    return RecognizedOCRPage(
        page_number=page.page_number,
        language=language,

        width=page.width,
        height=page.height,

        page_width=page.page_width,
        page_height=page.page_height,

        dpi=page.dpi,

        words=words,
        text=text,

        mean_confidence=confidence,
        low_confidence_words=low_confidence,

        elapsed_seconds=(
            time.monotonic() - started
        ),

        warnings=warnings,
    )


def recognize_ocr_pages(
    preprocessing: OCRPreprocessResult,
    source_dir: str | Path,
    language: str = DEFAULT_LANGUAGE,
) -> OCRRecognitionResult:

    validate_language(language)

    if len(preprocessing.pages) > MAX_OCR_PAGES:

        raise PDFLimitError(
            "Too many OCR pages"
        )

    result = OCRRecognitionResult(
        filename=preprocessing.filename,
        language=language,
        warnings=list(
            preprocessing.warnings
        ),
    )

    started = time.monotonic()

    total_pixels = 0
    total_bytes = 0

    seen_pages = set()

    for page in preprocessing.pages:

        validate_prepared_page(page)

        if page.page_number in seen_pages:

            raise ValueError(
                "Duplicate OCR page number"
            )

        seen_pages.add(
            page.page_number
        )

        total_pixels += (
            page.width * page.height
        )

        total_bytes += page.byte_size

        if total_pixels > MAX_TOTAL_PIXELS:

            raise PDFLimitError(
                "OCR total pixel limit exceeded"
            )

        if total_bytes > MAX_TOTAL_BYTES:

            raise PDFLimitError(
                "OCR total byte limit exceeded"
            )

        remaining = (
            TOTAL_TIMEOUT
            - (time.monotonic() - started)
        )

        if remaining <= 0:

            raise OCRRecognitionError(
                "Total OCR timeout exceeded"
            )

        recognized = recognize_page(
            page,
            source_dir,
            language=language,
            timeout=remaining,
            max_words=(
                MAX_TOTAL_WORDS
                - result.total_words
            ),
        )

        result.pages.append(
            recognized
        )

        result.total_words += len(
            recognized.words
        )

        result.warnings.extend(
            recognized.warnings
        )

    result.elapsed_seconds = (
        time.monotonic() - started
    )

    return result
