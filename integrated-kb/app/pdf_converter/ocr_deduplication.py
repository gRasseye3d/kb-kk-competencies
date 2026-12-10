"""Conservative detection of duplicate native and OCR text."""

import math
import unicodedata

from dataclasses import dataclass, field, replace

from .models import BoundingBox, ContentBlock

from .article_builder import (
    ArticleBlock,
    ArticleStructure,
)

from .ocr_adapter import AdaptedOCRDocument


MIN_OVERLAP_RATIO = 0.80
MIN_TEXT_CHARACTERS = 3


@dataclass(slots=True)
class DuplicateDecision:

    page_number: int
    text: str
    overlap_ratio: float
    removed_line_count: int


@dataclass(slots=True)
class DeduplicationResult:

    article: ArticleStructure

    decisions: list[DuplicateDecision] = field(
        default_factory=list
    )

    removed_block_count: int = 0
    removed_line_count: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


def normalize_text(text: str) -> str:

    normalized = unicodedata.normalize(
        "NFC",
        text,
    )

    return " ".join(
        normalized.split()
    )


def bbox_area(box: BoundingBox) -> float:

    values = (
        box.x0,
        box.top,
        box.x1,
        box.bottom,
    )

    if not all(
        math.isfinite(value)
        for value in values
    ):

        return 0.0

    width = box.x1 - box.x0
    height = box.bottom - box.top

    if width <= 0 or height <= 0:

        return 0.0

    area = width * height

    return area if math.isfinite(area) else 0.0


def overlap_ratio(
    first: BoundingBox,
    second: BoundingBox,
) -> float:

    first_area = bbox_area(first)
    second_area = bbox_area(second)

    if not first_area or not second_area:

        return 0.0

    width = max(
        0.0,
        min(first.x1, second.x1)
        - max(first.x0, second.x0),
    )

    height = max(
        0.0,
        min(first.bottom, second.bottom)
        - max(first.top, second.top),
    )

    return min(
        1.0,
        width * height
        / max(first_area, second_area),
    )


def is_duplicate(
    native: ContentBlock,
    recognized: ContentBlock,
) -> bool:

    if (
        native.page_number
        != recognized.page_number
    ):

        return False

    if native.kind != recognized.kind:

        return False

    if (
        native.heading_level
        != recognized.heading_level
    ):

        return False

    # Native formatting is more reliable than OCR.
    if native.kind == "heading":

        return False

    if any(
        span.bold or span.italic
        for line in native.lines
        for span in line.line.spans
    ):

        return False

    native_text = normalize_text(
        native.text
    )

    recognized_text = normalize_text(
        recognized.text
    )

    if len(
        "".join(native_text.split())
    ) < MIN_TEXT_CHARACTERS:

        return False

    if native_text != recognized_text:

        return False

    return (
        overlap_ratio(
            native.bbox,
            recognized.bbox,
        )
        >= MIN_OVERLAP_RATIO
    )


def remove_native_duplicates(
    article: ArticleStructure,
    adapted: AdaptedOCRDocument,
) -> DeduplicationResult:

    if article.filename != adapted.filename:

        raise ValueError(
            "OCR document filename mismatch"
        )

    recognized_by_page = {}

    for page in adapted.pages:

        if not (
            1 <= page.page_number
            <= article.page_count
        ):

            raise ValueError(
                "Unknown OCR page"
            )

        if page.page_number in recognized_by_page:

            raise ValueError(
                "Duplicate OCR page"
            )

        recognized_by_page[
            page.page_number
        ] = [
            block
            for block in page.blocks
            if isinstance(
                block,
                ContentBlock,
            )
        ]

    updated = replace(
        article,
        blocks=[],
        warnings=list(article.warnings),
    )

    result = DeduplicationResult(
        article=updated
    )

    used = set()

    for block in article.blocks:

        if (
            block.kind not in (
                "heading",
                "paragraph",
            )
            or not isinstance(
                block.content,
                ContentBlock,
            )
        ):

            updated.blocks.append(block)

            continue

        native = block.content

        candidates = [
            candidate
            for candidate in
            recognized_by_page.get(
                block.page_number,
                [],
            )
            if (
                id(candidate) not in used
                and is_duplicate(
                    native,
                    candidate,
                )
            )
        ]

        if len(candidates) != 1:

            updated.blocks.append(block)

            continue

        candidate = candidates[0]

        used.add(id(candidate))

        removed_lines = len(
            native.lines
        )

        result.decisions.append(
            DuplicateDecision(
                page_number=block.page_number,
                text=native.text,
                overlap_ratio=overlap_ratio(
                    native.bbox,
                    candidate.bbox,
                ),
                removed_line_count=removed_lines,
            )
        )

        result.removed_block_count += 1
        result.removed_line_count += removed_lines

    updated.source_line_count -= (
        result.removed_line_count
    )

    updated.preserved_line_count -= (
        result.removed_line_count
    )

    if (
        updated.source_line_count < 0
        or updated.preserved_line_count < 0
        or updated.source_line_count
        != updated.preserved_line_count
        + updated.replaced_table_line_count
    ):

        raise ValueError(
            "Duplicate line accounting mismatch"
        )

    if result.removed_block_count:

        result.warnings.append(
            "Удалено совпадающих текстовых "
            f"блоков: {result.removed_block_count}."
        )

    updated.warnings = list(
        dict.fromkeys(
            updated.warnings
            + result.warnings
        )
    )

    return result
