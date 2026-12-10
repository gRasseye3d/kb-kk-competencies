"""Conservative page classification for selective OCR."""

import math

from dataclasses import dataclass
from enum import Enum

from .models import BoundingBox, PageContent, PDFDocument


MIN_TEXT_CHARACTERS = 30
SCAN_IMAGE_COVERAGE = 0.80
MIN_SIGNIFICANT_IMAGE_COVERAGE = 0.01


class PageType(str, Enum):

    TEXT = "TEXT"
    MIXED = "MIXED"
    SCAN = "SCAN"
    UNKNOWN = "UNKNOWN"


@dataclass(slots=True)
class PageClassification:

    page_number: int
    page_type: PageType
    requires_ocr: bool
    reason: str

    text_characters: int = 0
    alphanumeric_characters: int = 0

    raw_image_count: int = 0
    visible_image_count: int = 0
    significant_image_count: int = 0

    image_coverage: float = 0.0
    largest_image_coverage: float = 0.0


def clip_rectangle(
    bbox: BoundingBox,
    width: float,
    height: float,
):

    coordinates = (
        bbox.x0,
        bbox.top,
        bbox.x1,
        bbox.bottom,
    )

    if not all(
        math.isfinite(value)
        for value in coordinates
    ):
        return None

    x0 = max(0.0, bbox.x0)
    y0 = max(0.0, bbox.top)

    x1 = min(width, bbox.x1)
    y1 = min(height, bbox.bottom)

    if x1 <= x0 or y1 <= y0:
        return None

    return x0, y0, x1, y1


def rectangle_area(rectangle):

    x0, y0, x1, y1 = rectangle

    return (x1 - x0) * (y1 - y0)


def union_area(rectangles):

    if not rectangles:
        return 0.0

    boundaries = sorted({
        coordinate
        for rectangle in rectangles
        for coordinate in (
            rectangle[0],
            rectangle[2],
        )
    })

    total = 0.0

    for left, right in zip(
        boundaries,
        boundaries[1:],
    ):

        intervals = sorted(
            (y0, y1)
            for x0, y0, x1, y1
            in rectangles
            if x0 < right and x1 > left
        )

        if not intervals:
            continue

        start, end = intervals[0]

        covered_height = 0.0

        for y0, y1 in intervals[1:]:

            if y0 <= end:

                end = max(end, y1)

            else:

                covered_height += end - start

                start, end = y0, y1

        covered_height += end - start

        total += (
            (right - left)
            * covered_height
        )

    return total


def classify_page(
    page: PageContent,
) -> PageClassification:

    if not (
        math.isfinite(page.width)
        and math.isfinite(page.height)
        and page.width > 0
        and page.height > 0
    ):

        raise ValueError(
            "Invalid page dimensions"
        )

    page_area = page.width * page.height

    if not math.isfinite(page_area):

        raise ValueError(
            "Invalid page area"
        )

    characters = sum(
        not character.isspace()
        for character in page.text
    )

    alphanumeric = sum(
        character.isalnum()
        for character in page.text
    )

    rectangles = []

    for image in page.images:

        rectangle = clip_rectangle(
            image.bbox,
            page.width,
            page.height,
        )

        if rectangle is not None:

            rectangles.append(rectangle)

    ratios = [
        rectangle_area(rectangle)
        / page_area
        for rectangle in rectangles
    ]

    coverage = min(
        1.0,
        union_area(rectangles)
        / page_area,
    )

    largest = max(
        ratios,
        default=0.0,
    )

    significant = sum(
        ratio >= MIN_SIGNIFICANT_IMAGE_COVERAGE
        for ratio in ratios
    )

    requires_ocr = False

    if (
        characters < MIN_TEXT_CHARACTERS
        and largest >= SCAN_IMAGE_COVERAGE
    ):

        page_type = PageType.SCAN

        requires_ocr = True

        reason = (
            "Large page image with "
            "insufficient embedded text"
        )

    elif characters > 0:

        if significant:

            page_type = PageType.MIXED

            reason = (
                "Embedded text and "
                "significant images"
            )

        else:

            page_type = PageType.TEXT

            reason = (
                "Embedded text without "
                "significant images"
            )

    else:

        page_type = PageType.UNKNOWN

        reason = (
            "Insufficient evidence "
            "for automatic OCR"
        )

    return PageClassification(
        page_number=page.number,
        page_type=page_type,
        requires_ocr=requires_ocr,
        reason=reason,
        text_characters=characters,
        alphanumeric_characters=alphanumeric,
        raw_image_count=len(page.images),
        visible_image_count=len(rectangles),
        significant_image_count=significant,
        image_coverage=coverage,
        largest_image_coverage=largest,
    )


def classify_document(
    document: PDFDocument,
) -> list[PageClassification]:

    return [
        classify_page(page)
        for page in document.pages
    ]
