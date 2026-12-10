"""Adapt recognized OCR content to semantic article models."""

import re

from dataclasses import dataclass, field
from statistics import median

from .models import (
    TextSpan,
    TextLine,
    StructuredLine,
    ContentBlock,
    ListBlock,
)

from .ocr_structure import (
    OCRLine,
    OCRParagraph,
    OCRPageStructure,
    OCRDocumentStructure,
)

from .lists import reconstruct_lists


OCR_FONT_NAME = "OCR-Estimated"

HEADING_HEIGHT_RATIO = 1.35
TITLE_HEIGHT_RATIO = 1.65

MAX_HEADING_LENGTH = 150
MIN_BODY_LINES = 3

LIST_MARKER_PATTERN = re.compile(
    r"^\s*(?:[•●▪◦‣–—*-]"
    r"|\d+(?:\.\d+)*[.)]"
    r"|[A-Za-zА-Яа-яЁё][.)])\s+"
)


@dataclass(slots=True)
class AdaptedOCRPage:

    page_number: int

    body_text_height: float = 0.0

    blocks: list[
        ContentBlock | ListBlock
    ] = field(default_factory=list)

    word_count: int = 0
    line_count: int = 0
    heading_count: int = 0
    list_count: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


@dataclass(slots=True)
class AdaptedOCRDocument:

    filename: str

    pages: list[AdaptedOCRPage] = field(
        default_factory=list
    )

    total_words: int = 0
    total_lines: int = 0
    total_headings: int = 0
    total_lists: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


def estimate_body_height(
    structure: OCRDocumentStructure,
) -> float:

    heights = [
        line.estimated_text_height
        for page in structure.pages
        for line in page.lines
        if (
            line.estimated_text_height > 0
            and len(line.text.strip()) >= 15
        )
    ]

    if len(heights) < MIN_BODY_LINES:

        return 0.0

    return float(median(heights))


def adapt_line(
    line: OCRLine,
) -> TextLine:

    spans = [
        TextSpan(
            text=word.text,
            bbox=word.bbox,
            font_name=OCR_FONT_NAME,
            font_size=(
                line.estimated_text_height
            ),
            bold=False,
            italic=False,
        )
        for word in line.words
    ]

    return TextLine(
        page_number=line.page_number,
        text=line.text,
        bbox=line.bbox,
        spans=spans,
        font_size=(
            line.estimated_text_height
        ),
        bold_ratio=0.0,
        italic_ratio=0.0,
    )


def detect_heading_level(
    paragraph: OCRParagraph,
    body_height: float,
    allow_title: bool = False,
) -> int:

    if body_height <= 0:

        return 0

    if len(paragraph.lines) != 1:

        return 0

    text = paragraph.text.strip()

    if (
        not text
        or len(text) > MAX_HEADING_LENGTH
        or not any(
            char.isalpha()
            for char in text
        )
    ):

        return 0

    if LIST_MARKER_PATTERN.match(text):

        return 0

    if text.endswith(
        (".", ",", ";", "!", "?")
    ):

        return 0

    height = (
        paragraph.lines[0]
        .estimated_text_height
    )

    ratio = height / body_height

    if (
        allow_title
        and paragraph.page_number == 1
        and ratio >= TITLE_HEIGHT_RATIO
    ):

        return 1

    if ratio >= HEADING_HEIGHT_RATIO:

        return 2

    return 0


def adapt_paragraph(
    paragraph: OCRParagraph,
    body_height: float,
    allow_title: bool = False,
) -> ContentBlock:

    heading_level = detect_heading_level(
        paragraph,
        body_height,
        allow_title=allow_title,
    )

    kind = (
        "heading"
        if heading_level
        else "paragraph"
    )

    lines = [
        StructuredLine(
            line=adapt_line(line),
            kind=kind,
            heading_level=heading_level,
        )
        for line in paragraph.lines
    ]

    heights = [
        line.estimated_text_height
        for line in paragraph.lines
    ]

    return ContentBlock(
        page_number=paragraph.page_number,
        kind=kind,
        text=paragraph.text,
        bbox=paragraph.bbox,
        lines=lines,
        heading_level=heading_level,
        font_size=(
            float(median(heights))
            if heights
            else 0.0
        ),
    )


def get_source_blocks(
    blocks: list[
        ContentBlock | ListBlock
    ],
) -> list[ContentBlock]:

    sources = []

    for block in blocks:

        if isinstance(block, ListBlock):

            sources.extend(
                item.source
                for item in block.items
            )

        else:

            sources.append(block)

    return sources


def adapt_page(
    page: OCRPageStructure,
    body_height: float,
) -> AdaptedOCRPage:

    blocks = [
        adapt_paragraph(
            paragraph,
            body_height,
            allow_title=(index == 0),
        )
        for index, paragraph in enumerate(
            page.paragraphs
        )
    ]

    structured = reconstruct_lists(
        blocks
    )

    source_blocks = get_source_blocks(
        structured
    )

    if [
        id(block)
        for block in source_blocks
    ] != [
        id(block)
        for block in blocks
    ]:

        raise ValueError(
            "OCR content block preservation failed"
        )

    lines = [
        line.line
        for block in source_blocks
        for line in block.lines
    ]

    spans = [
        span
        for line in lines
        for span in line.spans
    ]

    expected_words = [
        word.text
        for paragraph in page.paragraphs
        for line in paragraph.lines
        for word in line.words
    ]

    if [
        span.text
        for span in spans
    ] != expected_words:

        raise ValueError(
            "OCR word preservation failed"
        )

    if len(spans) != page.word_count:

        raise ValueError(
            "OCR word count mismatch"
        )

    if len(lines) != len(page.lines):

        raise ValueError(
            "OCR line count mismatch"
        )

    warnings = list(page.warnings)

    if body_height <= 0 and page.word_count:

        warnings.append(
            f"Page {page.page_number}: "
            "Insufficient evidence for "
            "OCR heading detection"
        )

    return AdaptedOCRPage(
        page_number=page.page_number,
        body_text_height=body_height,
        blocks=structured,
        word_count=len(spans),
        line_count=len(lines),
        heading_count=sum(
            block.kind == "heading"
            for block in blocks
        ),
        list_count=sum(
            isinstance(block, ListBlock)
            for block in structured
        ),
        warnings=warnings,
    )


def adapt_ocr_document(
    structure: OCRDocumentStructure,
) -> AdaptedOCRDocument:

    body_height = estimate_body_height(
        structure
    )

    result = AdaptedOCRDocument(
        filename=structure.filename,
        warnings=list(
            structure.warnings
        ),
    )

    seen = set()

    for page in sorted(
        structure.pages,
        key=lambda item: item.page_number,
    ):

        if page.page_number in seen:

            raise ValueError(
                "Duplicate OCR page number"
            )

        seen.add(page.page_number)

        adapted = adapt_page(
            page,
            body_height,
        )

        result.pages.append(adapted)

        result.total_words += (
            adapted.word_count
        )

        result.total_lines += (
            adapted.line_count
        )

        result.total_headings += (
            adapted.heading_count
        )

        result.total_lists += (
            adapted.list_count
        )

        result.warnings.extend(
            adapted.warnings
        )

    if (
        result.total_words
        != structure.total_words
        or result.total_lines
        != structure.total_lines
    ):

        raise ValueError(
            "OCR document accounting mismatch"
        )

    result.warnings = list(
        dict.fromkeys(result.warnings)
    )

    return result
