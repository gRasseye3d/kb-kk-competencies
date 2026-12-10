"""Merge adapted OCR content with the existing article structure."""

from dataclasses import dataclass, field, replace
from pathlib import Path

from .models import ContentBlock, ListBlock

from .article_builder import (
    ArticleBlock,
    ArticleStructure,
    union_bbox,
)

from .ocr_adapter import (
    AdaptedOCRDocument,
    get_source_blocks,
)

from .page_classifier import PageClassification


@dataclass(slots=True)
class OCRIntegrationResult:

    article: ArticleStructure

    integrated_pages: list[int] = field(
        default_factory=list
    )

    fallback_pages: list[int] = field(
        default_factory=list
    )

    ocr_word_count: int = 0
    ocr_line_count: int = 0
    ocr_block_count: int = 0

    warnings: list[str] = field(
        default_factory=list
    )


def make_article_block(
    block: ContentBlock | ListBlock,
) -> ArticleBlock:

    if isinstance(block, ListBlock):

        return ArticleBlock(
            page_number=block.page_number,
            kind="list",
            bbox=union_bbox([
                item.source.bbox
                for item in block.items
            ]),
            content=block,
        )

    if isinstance(block, ContentBlock):

        if block.kind not in (
            "heading",
            "paragraph",
        ):

            raise ValueError(
                "Unsupported OCR content block"
            )

        return ArticleBlock(
            page_number=block.page_number,
            kind=block.kind,
            bbox=block.bbox,
            content=block,
        )

    raise ValueError(
        "Unsupported OCR block type"
    )


def integrate_ocr_article(
    article: ArticleStructure,
    adapted: AdaptedOCRDocument,
    classifications: list[PageClassification],
) -> OCRIntegrationResult:

    if article.filename != adapted.filename:

        raise ValueError(
            "OCR document filename mismatch"
        )

    valid_pages = set(
        range(1, article.page_count + 1)
    )

    classification_map = {}

    for classification in classifications:

        number = classification.page_number

        if number not in valid_pages:

            raise ValueError(
                "Classification references unknown page"
            )

        if number in classification_map:

            raise ValueError(
                "Duplicate page classification"
            )

        classification_map[number] = (
            classification
        )

    if set(classification_map) != valid_pages:

        raise ValueError(
            "Incomplete page classification"
        )

    expected_pages = {
        number
        for number, classification
        in classification_map.items()
        if classification.requires_ocr
    }

    original_by_page = {
        number: []
        for number in valid_pages
    }

    for block in article.blocks:

        if block.page_number not in valid_pages:

            raise ValueError(
                "Article references unknown page"
            )

        original_by_page[
            block.page_number
        ].append(block)

    adapted_by_page = {}

    for page in adapted.pages:

        number = page.page_number

        if number not in expected_pages:

            raise ValueError(
                "Unexpected OCR page"
            )

        if number in adapted_by_page:

            raise ValueError(
                "Duplicate adapted OCR page"
            )

        adapted_by_page[number] = page

    merged = replace(
        article,
        blocks=[],
        warnings=list(article.warnings),
    )

    result = OCRIntegrationResult(
        article=merged,
        warnings=list(adapted.warnings),
    )

    for number in sorted(valid_pages):

        original_blocks = (
            original_by_page[number]
        )

        merged.blocks.extend(
            original_blocks
        )

        if number not in expected_pages:

            continue

        page = adapted_by_page.get(number)

        if page is None or not page.word_count:

            if page is not None and (
                page.blocks or page.line_count
            ):

                raise ValueError(
                    "Invalid empty OCR page"
                )

            result.fallback_pages.append(
                number
            )

            result.warnings.append(
                f"Страница {number}: "
                "OCR не предоставил текст. "
                "Исходное содержимое сохранено."
            )

            continue

        source_blocks = get_source_blocks(
            page.blocks
        )

        lines = [
            line.line
            for block in source_blocks
            for line in block.lines
        ]

        word_count = sum(
            len(line.spans)
            for line in lines
        )

        if (
            word_count != page.word_count
            or len(lines) != page.line_count
        ):

            raise ValueError(
                "OCR page accounting mismatch"
            )

        if not page.blocks or not lines:

            raise ValueError(
                "Missing OCR content"
            )

        if any(
            block.page_number != number
            for block in source_blocks
        ):

            raise ValueError(
                "Foreign OCR content block"
            )

        if any(
            line.page_number != number
            for line in lines
        ):

            raise ValueError(
                "Foreign OCR text line"
            )

        converted = [
            make_article_block(block)
            for block in page.blocks
        ]

        if any(
            block.page_number != number
            for block in converted
        ):

            raise ValueError(
                "Foreign OCR article block"
            )

        merged.blocks.extend(converted)

        result.integrated_pages.append(
            number
        )

        result.ocr_word_count += word_count

        result.ocr_line_count += len(lines)

        result.ocr_block_count += len(
            converted
        )

        result.warnings.extend(
            page.warnings
        )

    if (
        result.ocr_word_count
        != adapted.total_words
        or result.ocr_line_count
        != adapted.total_lines
    ):

        raise ValueError(
            "OCR document accounting mismatch"
        )

    merged.source_line_count += (
        result.ocr_line_count
    )

    merged.preserved_line_count += (
        result.ocr_line_count
    )

    if (
        merged.source_line_count
        != merged.preserved_line_count
        + merged.replaced_table_line_count
    ):

        raise ValueError(
            "Article line accounting mismatch"
        )

    for block in merged.blocks:

        if (
            block.kind == "heading"
            and isinstance(
                block.content,
                ContentBlock,
            )
            and block.content.heading_level == 1
        ):

            merged.title = block.content.text

            break

    if not merged.title.strip():

        merged.title = Path(
            merged.filename
        ).stem

    result.warnings = list(
        dict.fromkeys(result.warnings)
    )

    merged.warnings = list(
        dict.fromkeys(
            merged.warnings
            + result.warnings
        )
    )

    return result
