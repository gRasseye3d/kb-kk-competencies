"""Conservative removal of duplicated table text."""

import unicodedata

from collections import Counter
from dataclasses import dataclass, field

from .models import (
    BoundingBox,
    StructuredLine,
    TableRegion,
)


from .table_cell_validation import (
    validate_table_cells,
)


from .table_formatting import attach_cell_spans


GEOMETRY_TOLERANCE = 1.0


@dataclass(slots=True)
class TableTextDecision:
    table: TableRegion
    accepted: bool
    reason: str
    matched_lines: int = 0
    source_characters: int = 0
    table_characters: int = 0


@dataclass(slots=True)
class TableTextFilterResult:
    lines: list[StructuredLine] = field(
        default_factory=list
    )
    excluded: list[StructuredLine] = field(
        default_factory=list
    )
    tables: list[TableRegion] = field(
        default_factory=list
    )
    decisions: list[TableTextDecision] = field(
        default_factory=list
    )
    warnings: list[str] = field(
        default_factory=list
    )


def character_signature(text: str) -> Counter:

    normalized = unicodedata.normalize(
        "NFC", text
    )

    return Counter(
        char
        for char in normalized
        if not char.isspace()
    )


def contains_bbox(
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


def overlaps_bbox(
    first: BoundingBox,
    second: BoundingBox,
) -> bool:

    return (
        min(first.x1, second.x1)
        > max(first.x0, second.x0)
        and min(first.bottom, second.bottom)
        > max(first.top, second.top)
    )


def filter_table_text(
    lines: list[StructuredLine],
    tables: list[TableRegion],
) -> TableTextFilterResult:

    result = TableTextFilterResult()

    excluded_indices = set()

    ordered_tables = sorted(
        tables,
        key=lambda table: (
            table.page_number,
            table.bbox.top,
            table.bbox.x0,
        ),
    )

    for table in ordered_tables:

        decision = TableTextDecision(
            table=table,
            accepted=False,
            reason="",
        )

        result.decisions.append(decision)

        if not table.accepted:

            decision.reason = (
                "Table geometry not accepted"
            )

            continue

        if any(
            other is not table
            and other.accepted
            and other.page_number == table.page_number
            and overlaps_bbox(
                other.bbox,
                table.bbox,
            )
            for other in ordered_tables
        ):

            decision.reason = (
                "Overlapping table regions"
            )

            continue

        candidates = []
        partial_overlap = False

        for index, item in enumerate(lines):

            if (
                item.line.page_number
                != table.page_number
            ):
                continue

            bbox = item.line.bbox

            if contains_bbox(
                table.bbox,
                bbox,
            ):

                candidates.append(index)

            elif overlaps_bbox(
                table.bbox,
                bbox,
            ):

                partial_overlap = True

        decision.matched_lines = len(
            candidates
        )

        if partial_overlap:

            decision.reason = (
                "Text crosses table boundary"
            )

            continue

        if not candidates:

            decision.reason = (
                "No matching source text"
            )

            continue

        if any(
            index in excluded_indices
            for index in candidates
        ):

            decision.reason = (
                "Source text already assigned"
            )

            continue

        source_signature = character_signature(
            "\n".join(
                lines[index].line.text
                for index in candidates
            )
        )

        table_signature = character_signature(
            "\n".join(
                cell.text
                for cell in table.cells
            )
        )

        decision.source_characters = sum(
            source_signature.values()
        )

        decision.table_characters = sum(
            table_signature.values()
        )

        if not table_signature:

            decision.reason = (
                "Empty table content"
            )

            continue

        if source_signature != table_signature:

            decision.reason = (
                "Source and table text mismatch"
            )

            continue

        source_spans = [
            span
            for index in candidates
            for span in lines[index].line.spans
        ]

        cell_validation = validate_table_cells(
            table,
            source_spans,
        )

        if not cell_validation.accepted:

            decision.reason = cell_validation.reason

            continue

        decision.accepted = True

        decision.reason = (
            "Geometry and character inventory match"
        )

        excluded_indices.update(
            candidates
        )

        result.tables.append(
            attach_cell_spans(
                table,
                source_spans,
            )
        )

    for index, item in enumerate(lines):

        if index in excluded_indices:

            result.excluded.append(item)

        else:

            result.lines.append(item)

    for decision in result.decisions:

        if not decision.accepted:

            result.warnings.append(
                f"Page {decision.table.page_number}: "
                f"{decision.reason}"
            )

    return result
