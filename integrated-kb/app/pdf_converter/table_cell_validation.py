"""Conservative validation of PDF table cell contents."""

import math
import unicodedata

from collections import defaultdict
from dataclasses import dataclass

from .models import (
    BoundingBox,
    TableRegion,
    TextSpan,
)


from .table_grid import valid_grid


GEOMETRY_TOLERANCE = 1.0
MAX_COMPARISONS = 2_000_000


@dataclass(frozen=True, slots=True)
class CellValidationResult:

    accepted: bool
    reason: str
    checked_cells: int = 0
    assigned_spans: int = 0


def normalize_cell_text(text: str) -> str:

    return "".join(
        char
        for char in unicodedata.normalize(
            "NFC", text
        )
        if not char.isspace()
    )


def valid_bbox(box: BoundingBox) -> bool:

    return (
        all(
            math.isfinite(value)
            for value in (
                box.x0,
                box.top,
                box.x1,
                box.bottom,
            )
        )
        and box.x1 > box.x0
        and box.bottom > box.top
    )


def contains(
    outer: BoundingBox,
    inner: BoundingBox,
    tolerance: float = GEOMETRY_TOLERANCE,
) -> bool:

    return (
        inner.x0 >= outer.x0 - tolerance
        and inner.top >= outer.top - tolerance
        and inner.x1 <= outer.x1 + tolerance
        and inner.bottom <= outer.bottom + tolerance
    )


def overlaps(
    first: BoundingBox,
    second: BoundingBox,
) -> bool:

    return (
        min(first.x1, second.x1)
        > max(first.x0, second.x0)
        and min(first.bottom, second.bottom)
        > max(first.top, second.top)
    )


def reconstruct_cell_text(
    spans: list[TextSpan],
) -> str:

    rows = []

    for span in sorted(
        spans,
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
            center - rows[-1]["center"]
        ) <= tolerance:

            rows[-1]["spans"].append(span)

        else:

            rows.append({
                "center": center,
                "spans": [span],
            })

    return "\n".join(
        " ".join(
            span.text
            for span in sorted(
                row["spans"],
                key=lambda item: item.bbox.x0,
            )
        )
        for row in rows
    )


def validate_table_cells(
    table: TableRegion,
    spans: list[TextSpan],
) -> CellValidationResult:

    if not table.accepted:

        return CellValidationResult(
            False,
            "Table geometry not accepted",
        )

    if not valid_bbox(table.bbox):

        return CellValidationResult(
            False,
            "Invalid table bounding box",
        )

    if (
        not valid_grid(table)
    ):

        return CellValidationResult(
            False,
            "Invalid table dimensions",
        )

    positions = set()

    for cell in table.cells:

        if (
            cell.missing
            or cell.bbox is None
            or not valid_bbox(cell.bbox)
            or not contains(
                table.bbox,
                cell.bbox,
            )
        ):

            return CellValidationResult(
                False,
                "Invalid cell geometry",
            )

        position = (
            cell.row_index,
            cell.column_index,
        )

        if (
            position in positions
            or not (
                0 <= cell.row_index
                < table.row_count
            )
            or not (
                0 <= cell.column_index
                < table.column_count
            )
        ):

            return CellValidationResult(
                False,
                "Invalid cell position",
            )

        positions.add(position)

    source = [
        span
        for span in spans
        if span.text.strip()
    ]

    if not source:

        return CellValidationResult(
            False,
            "No source spans",
        )

    if (
        len(source) * len(table.cells)
        > MAX_COMPARISONS
    ):

        return CellValidationResult(
            False,
            "Cell validation work limit exceeded",
        )

    assignments = defaultdict(list)

    for span in source:

        if (
            not valid_bbox(span.bbox)
            or not math.isfinite(span.font_size)
            or span.font_size <= 0
            or not contains(
                table.bbox,
                span.bbox,
            )
        ):

            return CellValidationResult(
                False,
                "Invalid source span geometry",
            )

        candidates = [
            cell
            for cell in table.cells
            if contains(
                cell.bbox,
                span.bbox,
            )
        ]

        if len(candidates) != 1:

            return CellValidationResult(
                False,
                "Ambiguous or unassigned cell span",
            )

        cell = candidates[0]

        if any(
            other is not cell
            and overlaps(
                other.bbox,
                span.bbox,
            )
            for other in table.cells
        ):

            return CellValidationResult(
                False,
                "Source span crosses cell boundary",
            )

        assignments[
            (cell.row_index, cell.column_index)
        ].append(span)

    checked = 0

    for cell in table.cells:

        key = (
            cell.row_index,
            cell.column_index,
        )

        reconstructed = reconstruct_cell_text(
            assignments.get(key, [])
        )

        if normalize_cell_text(
            reconstructed
        ) != normalize_cell_text(cell.text):

            return CellValidationResult(
                False,
                "Cell text sequence mismatch",
                checked,
                len(source),
            )

        checked += 1

    return CellValidationResult(
        True,
        "Cell text sequences match",
        checked,
        len(source),
    )
