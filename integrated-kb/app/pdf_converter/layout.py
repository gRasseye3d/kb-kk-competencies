"""Reconstruct text lines from positioned PDF words."""

from collections import Counter

from .models import (
    BoundingBox,
    TextSpan,
    TextLine,
    PageContent,
    PDFDocument,
)


def vertical_center(span: TextSpan) -> float:
    return (span.bbox.top + span.bbox.bottom) / 2


def dominant_font_size(spans: list[TextSpan]) -> float:
    """Find the font size covering most characters."""

    sizes = Counter()

    for span in spans:
        size = round(span.font_size, 1)
        sizes[size] += max(len(span.text), 1)

    if not sizes:
        return 0.0

    return sizes.most_common(1)[0][0]


def join_spans(spans: list[TextSpan]) -> str:
    """Join words while respecting horizontal spacing."""

    if not spans:
        return ""

    result = [spans[0].text]

    for previous, current in zip(spans, spans[1:]):
        gap = current.bbox.x0 - previous.bbox.x1

        font_size = max(
            min(previous.font_size, current.font_size),
            1.0,
        )

        if gap > font_size * 0.12:
            result.append(" ")

        result.append(current.text)

    return "".join(result)


def build_line(
    page_number: int,
    spans: list[TextSpan],
) -> TextLine:
    """Build a logical line from its text spans."""

    ordered = sorted(
        spans,
        key=lambda span: span.bbox.x0,
    )

    total_chars = sum(
        len(span.text) for span in ordered
    ) or 1

    bold_chars = sum(
        len(span.text)
        for span in ordered
        if span.bold
    )

    italic_chars = sum(
        len(span.text)
        for span in ordered
        if span.italic
    )

    return TextLine(
        page_number=page_number,
        text=join_spans(ordered),
        bbox=BoundingBox(
            x0=min(s.bbox.x0 for s in ordered),
            top=min(s.bbox.top for s in ordered),
            x1=max(s.bbox.x1 for s in ordered),
            bottom=max(s.bbox.bottom for s in ordered),
        ),
        spans=ordered,
        font_size=dominant_font_size(ordered),
        bold_ratio=bold_chars / total_chars,
        italic_ratio=italic_chars / total_chars,
    )


def split_horizontal_groups(
    spans: list[TextSpan],
) -> list[list[TextSpan]]:
    """Separate words divided by unusually large gaps."""

    ordered = sorted(
        spans,
        key=lambda span: span.bbox.x0,
    )

    if not ordered:
        return []

    groups = [[ordered[0]]]

    for previous, current in zip(ordered, ordered[1:]):
        gap = current.bbox.x0 - previous.bbox.x1

        font_size = max(
            previous.font_size,
            current.font_size,
            1.0,
        )

        threshold = max(18.0, font_size * 3.0)

        if gap > threshold:
            groups.append([current])
        else:
            groups[-1].append(current)

    return groups


def reconstruct_page_lines(
    page: PageContent,
) -> list[TextLine]:
    """Group positioned words into visual text lines."""

    spans = sorted(
        (
            span
            for span in page.spans
            if span.text.strip()
        ),
        key=lambda span: (
            vertical_center(span),
            span.bbox.x0,
        ),
    )

    rows: list[list[TextSpan]] = []
    current: list[TextSpan] = []
    current_center = 0.0

    for span in spans:
        center = vertical_center(span)

        tolerance = max(
            1.5,
            min(3.0, span.font_size * 0.25),
        )

        if not current:
            current = [span]
            current_center = center
            continue

        if abs(center - current_center) <= tolerance:
            current.append(span)
        else:
            rows.append(current)
            current = [span]
            current_center = center

    if current:
        rows.append(current)

    lines = []

    for row in rows:
        for group in split_horizontal_groups(row):
            lines.append(
                build_line(page.number, group)
            )

    return sorted(
        lines,
        key=lambda line: (
            line.bbox.top,
            line.bbox.x0,
        ),
    )


def reconstruct_document_lines(
    document: PDFDocument,
) -> list[TextLine]:
    """Reconstruct lines across all document pages."""

    return [
        line
        for page in document.pages
        for line in reconstruct_page_lines(page)
    ]
