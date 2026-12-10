"""Detect repeated page furniture conservatively."""

import math
import re
import unicodedata

from collections import defaultdict

from .models import (
    PDFDocument,
    StructuredLine,
    ExcludedLine,
    HeaderFooterResult,
)

from .structure import detect_document_structure


EDGE_RATIO = 0.08
MIN_REPEAT_RATIO = 0.60
MIN_REPEAT_PAGES = 3


PAGE_NUMBER_PATTERN = re.compile(
    r"^(?:(?:page|страница|стр\.?)\s+)?"
    r"(\d{1,4})"
    r"(?:\s*(?:/|of|из)\s*(\d{1,4}))?$",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    """Normalize whitespace and Unicode for comparisons."""

    text = unicodedata.normalize("NFKC", text)

    return " ".join(
        text.casefold().split()
    )


def get_edge_zone(
    item: StructuredLine,
    page_height: float,
) -> str | None:
    """Return header or footer for lines near page edges."""

    if page_height <= 0:
        return None

    box = item.line.bbox

    if box.bottom <= page_height * EDGE_RATIO:
        return "header"

    if box.top >= page_height * (1 - EDGE_RATIO):
        return "footer"

    return None


def filter_repeated_headers_footers(
    lines: list[StructuredLine],
    page_sizes: dict[int, tuple[float, float]],
) -> HeaderFooterResult:
    """Separate repeated page furniture from article content."""

    page_count = len(page_sizes)

    result = HeaderFooterResult()

    if page_count < 2:
        result.lines = list(lines)
        return result

    repeated = defaultdict(list)
    page_numbers = defaultdict(list)

    for index, item in enumerate(lines):

        line = item.line

        if item.heading_level == 1:
            continue

        width, height = page_sizes.get(
            line.page_number,
            (0.0, 0.0),
        )

        if width <= 0 or height <= 0:
            continue

        zone = get_edge_zone(item, height)

        if zone is None:
            continue

        text = normalize_text(line.text)

        if not text or len(text) > 200:
            continue

        x_position = round(
            line.bbox.x0 / width,
            1,
        )

        y_position = round(
            line.bbox.top / height,
            2,
        )

        position_key = (
            zone,
            x_position,
            y_position,
            round(line.font_size, 1),
        )

        number_match = PAGE_NUMBER_PATTERN.fullmatch(
            text
        )

        if number_match:
            number = int(number_match.group(1))
            total = number_match.group(2)

            if total is not None:
                if int(total) != page_count:
                    continue

            offset = number - line.page_number

            if number >= 1 and abs(offset) <= 10:
                key = (
                    position_key,
                    offset,
                    total is not None,
                )

                page_numbers[key].append(index)

            continue

        repeated[
            (position_key, text)
        ].append(index)

    excluded_indices = {}

    required_repeats = max(
        MIN_REPEAT_PAGES,
        math.ceil(
            page_count * MIN_REPEAT_RATIO
        ),
    )

    for key, indices in repeated.items():

        pages = {
            lines[index].line.page_number
            for index in indices
        }

        if len(pages) < required_repeats:
            continue

        position_key, _ = key
        zone = position_key[0]

        for index in indices:
            excluded_indices[index] = (
                f"repeated_{zone}"
            )

    required_numbers = max(
        2,
        math.ceil(
            page_count * MIN_REPEAT_RATIO
        ),
    )

    for indices in page_numbers.values():

        pages = {
            lines[index].line.page_number
            for index in indices
        }

        if len(pages) < required_numbers:
            continue

        for index in indices:
            excluded_indices[index] = "page_number"

    for index, item in enumerate(lines):

        reason = excluded_indices.get(index)

        if reason is None:
            result.lines.append(item)
        else:
            result.excluded.append(
                ExcludedLine(
                    source=item,
                    reason=reason,
                )
            )

    return result


def filter_document_headers_footers(
    document: PDFDocument,
) -> HeaderFooterResult:
    """Detect repeated headers and footers in a PDF."""

    lines = detect_document_structure(document)

    page_sizes = {
        page.number: (
            page.width,
            page.height,
        )
        for page in document.pages
    }

    return filter_repeated_headers_footers(
        lines,
        page_sizes,
    )
