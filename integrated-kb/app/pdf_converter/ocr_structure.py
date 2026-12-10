"""Reconstruct logical lines and paragraphs from OCR words."""

import math

from dataclasses import dataclass, field
from statistics import median

from .models import BoundingBox

from .ocr_recognizer import (
    OCRWord,
    RecognizedOCRPage,
    OCRRecognitionResult,
    LOW_CONFIDENCE_THRESHOLD,
    MAX_TOTAL_WORDS,
)


@dataclass(slots=True)
class OCRLine:

    page_number: int
    block_number: int
    paragraph_number: int
    line_number: int

    text: str
    bbox: BoundingBox

    words: list[OCRWord] = field(
        default_factory=list
    )

    estimated_text_height: float = 0.0
    mean_confidence: float = 0.0
    low_confidence_words: int = 0


@dataclass(slots=True)
class OCRParagraph:

    page_number: int
    block_number: int
    paragraph_number: int

    text: str
    bbox: BoundingBox

    lines: list[OCRLine] = field(
        default_factory=list
    )

    mean_confidence: float = 0.0
    low_confidence_words: int = 0


@dataclass(slots=True)
class OCRPageStructure:

    page_number: int
    width: float
    height: float

    lines: list[OCRLine] = field(
        default_factory=list
    )

    paragraphs: list[OCRParagraph] = field(
        default_factory=list
    )

    word_count: int = 0
    text: str = ""

    warnings: list[str] = field(
        default_factory=list
    )


@dataclass(slots=True)
class OCRDocumentStructure:

    filename: str

    pages: list[OCRPageStructure] = field(
        default_factory=list
    )

    total_words: int = 0
    total_lines: int = 0
    total_paragraphs: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


def union_bbox(
    boxes: list[BoundingBox],
) -> BoundingBox:

    if not boxes:

        raise ValueError(
            "Cannot merge empty bounding boxes"
        )

    return BoundingBox(
        x0=min(
            box.x0 for box in boxes
        ),

        top=min(
            box.top for box in boxes
        ),

        x1=max(
            box.x1 for box in boxes
        ),

        bottom=max(
            box.bottom for box in boxes
        ),
    )


def validate_word(
    word: OCRWord,
    page: RecognizedOCRPage,
):

    if word.page_number != page.page_number:

        raise ValueError(
            "OCR word belongs to another page"
        )

    if not word.text.strip():

        raise ValueError(
            "Empty OCR word"
        )

    if min(
        word.block_number,
        word.paragraph_number,
        word.line_number,
        word.word_number,
    ) <= 0:

        raise ValueError(
            "Invalid OCR word identifiers"
        )

    if not (
        math.isfinite(word.confidence)
        and 0 <= word.confidence <= 100
    ):

        raise ValueError(
            "Invalid OCR confidence"
        )

    box = word.bbox

    if not all(
        math.isfinite(value)
        for value in (
            box.x0,
            box.top,
            box.x1,
            box.bottom,
        )
    ):

        raise ValueError(
            "Non-finite OCR coordinates"
        )

    if not (
        0 <= box.x0
        < box.x1
        <= page.page_width + 0.000001

        and

        0 <= box.top
        < box.bottom
        <= page.page_height + 0.000001
    ):

        raise ValueError(
            "OCR word outside page bounds"
        )


def mean_confidence(
    words: list[OCRWord],
) -> float:

    if not words:
        return 0.0

    return sum(
        word.confidence
        for word in words
    ) / len(words)


def count_low_confidence(
    words: list[OCRWord],
) -> int:

    return sum(
        word.confidence
        < LOW_CONFIDENCE_THRESHOLD
        for word in words
    )


def build_line(
    words: list[OCRWord],
) -> OCRLine:

    if not words:

        raise ValueError(
            "Cannot build empty OCR line"
        )

    ordered = sorted(
        words,
        key=lambda word: word.word_number,
    )

    first = ordered[0]

    expected = (
        first.page_number,
        first.block_number,
        first.paragraph_number,
        first.line_number,
    )

    seen = set()

    for word in ordered:

        current = (
            word.page_number,
            word.block_number,
            word.paragraph_number,
            word.line_number,
        )

        if current != expected:

            raise ValueError(
                "Words belong to different OCR lines"
            )

        if word.word_number in seen:

            raise ValueError(
                "Duplicate OCR word number"
            )

        seen.add(word.word_number)

    return OCRLine(
        page_number=first.page_number,
        block_number=first.block_number,
        paragraph_number=first.paragraph_number,
        line_number=first.line_number,

        text=" ".join(
            word.text
            for word in ordered
        ),

        bbox=union_bbox([
            word.bbox
            for word in ordered
        ]),

        words=ordered,

        estimated_text_height=median([
            word.bbox.bottom
            - word.bbox.top
            for word in ordered
        ]),

        mean_confidence=(
            mean_confidence(ordered)
        ),

        low_confidence_words=(
            count_low_confidence(ordered)
        ),
    )


def build_paragraph(
    lines: list[OCRLine],
) -> OCRParagraph:

    if not lines:

        raise ValueError(
            "Cannot build empty OCR paragraph"
        )

    ordered = sorted(
        lines,
        key=lambda line: line.line_number,
    )

    first = ordered[0]

    expected = (
        first.page_number,
        first.block_number,
        first.paragraph_number,
    )

    seen = set()

    for line in ordered:

        current = (
            line.page_number,
            line.block_number,
            line.paragraph_number,
        )

        if current != expected:

            raise ValueError(
                "Lines belong to different paragraphs"
            )

        if line.line_number in seen:

            raise ValueError(
                "Duplicate OCR line number"
            )

        seen.add(line.line_number)

    words = [
        word
        for line in ordered
        for word in line.words
    ]

    return OCRParagraph(
        page_number=first.page_number,
        block_number=first.block_number,
        paragraph_number=first.paragraph_number,

        text=" ".join(
            line.text
            for line in ordered
        ),

        bbox=union_bbox([
            line.bbox
            for line in ordered
        ]),

        lines=ordered,

        mean_confidence=(
            mean_confidence(words)
        ),

        low_confidence_words=(
            count_low_confidence(words)
        ),
    )


def reconstruct_ocr_page(
    page: RecognizedOCRPage,
) -> OCRPageStructure:

    if page.page_number <= 0:

        raise ValueError(
            "Invalid OCR page number"
        )

    if not (
        math.isfinite(page.page_width)
        and page.page_width > 0
        and math.isfinite(page.page_height)
        and page.page_height > 0
    ):

        raise ValueError(
            "Invalid OCR page dimensions"
        )

    if len(page.words) > MAX_TOTAL_WORDS:

        raise ValueError(
            "OCR word limit exceeded"
        )

    line_groups = {}

    for word in page.words:

        validate_word(
            word,
            page,
        )

        key = (
            word.block_number,
            word.paragraph_number,
            word.line_number,
        )

        line_groups.setdefault(
            key,
            [],
        ).append(word)

    lines = [
        build_line(line_groups[key])
        for key in sorted(line_groups)
    ]

    paragraph_groups = {}

    for line in lines:

        key = (
            line.block_number,
            line.paragraph_number,
        )

        paragraph_groups.setdefault(
            key,
            [],
        ).append(line)

    paragraphs = [
        build_paragraph(
            paragraph_groups[key]
        )
        for key in sorted(paragraph_groups)
    ]

    reconstructed_words = [
        word
        for paragraph in paragraphs
        for line in paragraph.lines
        for word in line.words
    ]

    if sorted(
        id(word)
        for word in reconstructed_words
    ) != sorted(
        id(word)
        for word in page.words
    ):

        raise ValueError(
            "OCR word preservation check failed"
        )

    return OCRPageStructure(
        page_number=page.page_number,

        width=page.page_width,
        height=page.page_height,

        lines=lines,
        paragraphs=paragraphs,

        word_count=len(
            reconstructed_words
        ),

        text="\n\n".join(
            paragraph.text
            for paragraph in paragraphs
        ),

        warnings=list(
            page.warnings
        ),
    )


def reconstruct_ocr_document(
    recognition: OCRRecognitionResult,
) -> OCRDocumentStructure:

    result = OCRDocumentStructure(
        filename=recognition.filename,
        warnings=list(
            recognition.warnings
        ),
    )

    seen = set()

    for page in sorted(
        recognition.pages,
        key=lambda item: item.page_number,
    ):

        if page.page_number in seen:

            raise ValueError(
                "Duplicate OCR page number"
            )

        seen.add(page.page_number)

        if (
            result.total_words
            + len(page.words)
            > MAX_TOTAL_WORDS
        ):

            raise ValueError(
                "OCR document word limit exceeded"
            )

        structure = reconstruct_ocr_page(
            page
        )

        result.pages.append(
            structure
        )

        result.total_words += (
            structure.word_count
        )

        result.total_lines += len(
            structure.lines
        )

        result.total_paragraphs += len(
            structure.paragraphs
        )

    if (
        result.total_words
        != recognition.total_words
    ):

        raise ValueError(
            "OCR document word count mismatch"
        )

    return result
