"""Conservative reading-order reconstruction."""

from collections import defaultdict
from statistics import median

from .models import (
    PDFDocument,
    StructuredLine,
    ReadingOrderResult,
)

from .headers_footers import (
    filter_document_headers_footers,
)


MIN_COLUMN_LINES = 5
MIN_GUTTER_RATIO = 0.035
MIN_LINE_WIDTH_RATIO = 0.16


def position_key(item: StructuredLine):
    box = item.line.bbox

    return (
        box.top,
        box.x0,
    )


def split_columns(
    lines: list[StructuredLine],
    boundary: float,
    gutter: float,
):
    left = []
    right = []
    spanning = []

    for item in lines:
        box = item.line.bbox

        if box.x1 <= boundary - gutter / 2:
            left.append(item)

        elif box.x0 >= boundary + gutter / 2:
            right.append(item)

        else:
            spanning.append(item)

    return left, right, spanning


def vertical_overlap(
    left: list[StructuredLine],
    right: list[StructuredLine],
) -> float:

    left_top = min(
        item.line.bbox.top for item in left
    )

    left_bottom = max(
        item.line.bbox.bottom for item in left
    )

    right_top = min(
        item.line.bbox.top for item in right
    )

    right_bottom = max(
        item.line.bbox.bottom for item in right
    )

    overlap = max(
        0.0,
        min(left_bottom, right_bottom)
        - max(left_top, right_top),
    )

    height = min(
        left_bottom - left_top,
        right_bottom - right_top,
    )

    return overlap / height if height > 0 else 0.0


def aligned_row_ratio(
    left: list[StructuredLine],
    right: list[StructuredLine],
) -> float:
    """Detect repeated row alignment typical of tables."""

    aligned = 0

    for a in left:

        tolerance = max(
            1.5,
            a.line.font_size * 0.25,
        )

        if any(
            abs(
                a.line.bbox.top
                - b.line.bbox.top
            ) <= tolerance
            for b in right
        ):
            aligned += 1

    return aligned / len(left) if left else 0.0


def find_column_boundary(
    lines: list[StructuredLine],
    page_width: float,
) -> float | None:

    if page_width <= 0:
        return None

    body = [
        item
        for item in lines
        if item.kind == "paragraph"
    ]

    if len(body) < MIN_COLUMN_LINES * 2:
        return None

    gutter = page_width * MIN_GUTTER_RATIO

    best_boundary = None
    best_score = 0.0

    for percentage in range(35, 66, 2):

        boundary = (
            page_width * percentage / 100
        )

        left, right, spanning = split_columns(
            body,
            boundary,
            gutter,
        )

        if min(len(left), len(right)) < MIN_COLUMN_LINES:
            continue

        if len(spanning) > len(body) * 0.10:
            continue

        left_width = median(
            item.line.bbox.x1
            - item.line.bbox.x0
            for item in left
        )

        right_width = median(
            item.line.bbox.x1
            - item.line.bbox.x0
            for item in right
        )

        if min(left_width, right_width) < (
            page_width * MIN_LINE_WIDTH_RATIO
        ):
            continue

        overlap = vertical_overlap(left, right)

        if overlap < 0.60:
            continue

        if aligned_row_ratio(left, right) >= 0.80:
            continue

        balance = (
            min(len(left), len(right))
            / max(len(left), len(right))
        )

        coverage = (
            (len(left) + len(right))
            / len(body)
        )

        score = (
            balance
            * overlap
            * coverage
        )

        if score > best_score:
            best_score = score
            best_boundary = boundary

    return best_boundary


def restore_page_order(
    page_number: int,
    lines: list[StructuredLine],
    page_width: float,
    has_images: bool = False,
) -> ReadingOrderResult:

    original = sorted(
        lines,
        key=position_key,
    )

    def fallback(reason):
        return ReadingOrderResult(
            page_number=page_number,
            mode="visual",
            lines=original,
            reason=reason,
        )

    if has_images:
        return fallback(
            "Image regions require unified layout analysis"
        )

    boundary = find_column_boundary(
        original,
        page_width,
    )

    if boundary is None:
        return fallback(
            "No confident two-column layout"
        )

    gutter = page_width * MIN_GUTTER_RATIO

    left, right, spanning = split_columns(
        original,
        boundary,
        gutter,
    )

    if any(
        item.kind != "heading"
        for item in spanning
    ):
        return fallback(
            "Text crosses the column boundary"
        )

    for heading in spanning:

        box = heading.line.bbox

        if any(
            item.line.bbox.top < box.bottom
            and item.line.bbox.bottom > box.top
            for item in left + right
        ):
            return fallback(
                "Heading overlaps column content"
            )

    ordered = []
    remaining_left = list(left)
    remaining_right = list(right)

    for heading in sorted(
        spanning,
        key=position_key,
    ):

        top = heading.line.bbox.top

        ordered.extend(
            item
            for item in remaining_left
            if item.line.bbox.top < top
        )

        ordered.extend(
            item
            for item in remaining_right
            if item.line.bbox.top < top
        )

        remaining_left = [
            item
            for item in remaining_left
            if item.line.bbox.top >= top
        ]

        remaining_right = [
            item
            for item in remaining_right
            if item.line.bbox.top >= top
        ]

        ordered.append(heading)

    ordered.extend(remaining_left)
    ordered.extend(remaining_right)

    return ReadingOrderResult(
        page_number=page_number,
        mode="two_columns",
        lines=ordered,
        column_boundary=boundary,
        reason="Consistent two-column geometry",
    )


def restore_document_order(
    document: PDFDocument,
    remove_page_furniture: bool = False,
) -> list[ReadingOrderResult]:

    filtered = filter_document_headers_footers(
        document
    )

    if remove_page_furniture:
        lines = filtered.lines
    else:
        lines = (
            filtered.lines
            + [
                item.source
                for item in filtered.excluded
            ]
        )

    by_page = defaultdict(list)

    for item in lines:
        by_page[
            item.line.page_number
        ].append(item)

    return [
        restore_page_order(
            page_number=page.number,
            lines=by_page[page.number],
            page_width=page.width,
            has_images=bool(page.images),
        )
        for page in document.pages
    ]
