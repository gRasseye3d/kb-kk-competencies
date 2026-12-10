"""Preserve verified inline formatting inside PDF table cells."""

from dataclasses import replace

from .models import TableCell, TableRegion, TextSpan

from .table_cell_validation import contains

from .inline_formatting import (
    InlineRun,
    render_runs,
)


def attach_cell_spans(
    table: TableRegion,
    spans: list[TextSpan],
) -> TableRegion:
    """Return a copy with source spans assigned to cells."""

    cells = []

    for cell in table.cells:

        assigned = [
            span
            for span in spans
            if span.text.strip()
            and cell.bbox is not None
            and contains(cell.bbox, span.bbox)
        ]

        cells.append(
            replace(
                cell,
                source_spans=assigned,
            )
        )

    return replace(table, cells=cells)


def build_cell_runs(
    cell: TableCell,
) -> list[InlineRun]:
    """Preserve original cell text and transfer verified styles."""

    text = cell.text

    if not cell.source_spans:
        return [InlineRun(text)]

    rows = []

    for span in sorted(
        cell.source_spans,
        key=lambda item: (
            item.bbox.top,
            item.bbox.x0,
        ),
    ):

        center = (
            span.bbox.top + span.bbox.bottom
        ) / 2

        tolerance = max(
            1.5,
            min(3.0, span.font_size * 0.25),
        )

        if rows and abs(
            center - rows[-1][0]
        ) <= tolerance:

            rows[-1][1].append(span)

        else:

            rows.append((center, [span]))

    ordered = [
        span
        for _, row in rows
        for span in sorted(
            row,
            key=lambda item: item.bbox.x0,
        )
    ]

    runs = []
    position = 0

    for span in ordered:

        if not span.text:
            continue

        start = text.find(
            span.text,
            position,
        )

        if start < 0:
            return [InlineRun(text)]

        gap = text[position:start]

        if gap and not gap.isspace():
            return [InlineRun(text)]

        if gap:
            runs.append(InlineRun(gap))

        runs.append(
            InlineRun(
                text=span.text,
                bold=span.bold,
                italic=span.italic,
                href=span.href,
            )
        )

        position = start + len(span.text)

    tail = text[position:]

    if tail and not tail.isspace():
        return [InlineRun(text)]

    if tail:
        runs.append(InlineRun(tail))

    if "".join(
        run.text for run in runs
    ) != text:

        return [InlineRun(text)]

    return runs


def render_formatted_cell(
    cell: TableCell,
) -> str:
    """Render styles while preserving cell line breaks."""

    runs = build_cell_runs(cell)

    lines = [[]]

    for run in runs:

        normalized = (
            run.text.replace("\r\n", "\n")
            .replace("\r", "\n")
        )

        parts = normalized.split("\n")

        for index, part in enumerate(parts):

            if index:
                lines.append([])

            if part:
                lines[-1].append(
                    InlineRun(
                        text=part,
                        bold=run.bold,
                        italic=run.italic,
                        href=run.href,
                    )
                )

    return "<br>".join(
        render_runs(line)
        for line in lines
    )
