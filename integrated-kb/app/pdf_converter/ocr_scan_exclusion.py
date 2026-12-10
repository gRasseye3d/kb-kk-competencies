"""Apply explicitly confirmed scan exclusions."""

from dataclasses import dataclass, replace

from .full_service import FullConversionResult
from .article_html import render_article
from .image_optimizer import ImagePlacement


@dataclass(frozen=True, slots=True)
class ScanExclusionResult:

    conversion: FullConversionResult
    excluded_pages: tuple[int, ...]
    excluded_image_count: int


def exclude_confirmed_scans(
    result: FullConversionResult,
    confirmed_pages: set[int],
) -> ScanExclusionResult:

    requested = set(confirmed_pages)

    if any(
        type(number) is not int
        or not 1 <= number <= result.page_count
        for number in requested
    ):
        raise ValueError(
            "Invalid confirmed page number"
        )

    decisions = {}

    for decision in result.scan_exclusion_decisions:

        if decision.page_number in decisions:
            raise ValueError(
                "Duplicate scan exclusion decision"
            )

        decisions[decision.page_number] = decision

    eligible = {
        number
        for number, decision in decisions.items()
        if decision.eligible
    }

    if not requested <= eligible:
        raise ValueError(
            "Requested page is not eligible for exclusion"
        )

    if not requested:
        return ScanExclusionResult(
            conversion=result,
            excluded_pages=(),
            excluded_image_count=0,
        )

    if result.ocr is None:
        raise ValueError("Missing OCR result")

    remove_ids = set()

    for number in sorted(requested):

        if (
            number not in result.ocr.processed_pages
            or number in result.ocr.failed_pages
        ):
            raise ValueError(
                "OCR page was not successfully processed"
            )

        images = [
            block
            for block in result.article.blocks
            if block.page_number == number
            and block.kind == "image"
        ]

        if len(images) != 1:
            raise ValueError(
                "Expected exactly one scan image"
            )

        image = images[0]

        if not isinstance(
            image.content, ImagePlacement
        ):
            raise ValueError(
                "Invalid scan image placement"
            )

        if image.content.page_number != number:
            raise ValueError(
                "Scan image page mismatch"
            )

        adapted = [
            page
            for page in result.ocr.adapted.pages
            if page.page_number == number
        ]

        if (
            len(adapted) != 1
            or not adapted[0].blocks
            or adapted[0].word_count <= 0
        ):
            raise ValueError(
                "Missing recognized page content"
            )

        if not all(
            any(
                block.page_number == number
                and block.content is source
                for block in result.article.blocks
            )
            for source in adapted[0].blocks
        ):
            raise ValueError(
                "OCR content is not fully integrated"
            )

        remove_ids.add(id(image))

    retained = [
        block
        for block in result.article.blocks
        if id(block) not in remove_ids
    ]

    image_count = sum(
        block.kind == "image"
        for block in retained
    )

    if (
        result.article.image_count - image_count
        != len(requested)
    ):
        raise ValueError(
            "Image accounting mismatch"
        )

    pages = tuple(sorted(requested))

    warning = (
        "По подтверждению пользователя "
        "исключены изображения сканов страниц: "
        + ", ".join(map(str, pages))
        + ". Сверьте текст с оригинальным PDF."
    )

    article = replace(
        result.article,
        blocks=retained,
        image_count=image_count,
        warnings=list(dict.fromkeys(
            result.article.warnings + [warning]
        )),
    )

    updated = replace(
        result,
        article=article,
        html=render_article(article),
        warnings=list(dict.fromkeys(
            result.warnings + [warning]
        )),
        scan_exclusion_decisions=[
            decision
            for decision in result.scan_exclusion_decisions
            if decision.page_number not in requested
        ],
    )

    return ScanExclusionResult(
        conversion=updated,
        excluded_pages=pages,
        excluded_image_count=len(remove_ids),
    )
