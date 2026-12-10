"""Conservative detection of table header rows."""

from .models import TableCell, TableRegion

from .table_formatting import build_cell_runs


MAX_BODY_BOLD_RATIO = 0.25


def count_styles(cell: TableCell) -> tuple[int, int]:

    runs = build_cell_runs(cell)

    total = 0
    bold = 0

    for run in runs:

        count = sum(
            not char.isspace()
            for char in run.text
        )

        total += count

        if run.bold:
            bold += count

    return total, bold


def detect_first_row_header(
    table: TableRegion,
) -> bool:

    if (
        not table.accepted
        or table.row_count < 2
        or table.column_count < 2
        or len(table.cells)
        != table.row_count * table.column_count
    ):
        return False

    positions = set()

    header = []
    body = []

    for cell in table.cells:

        position = (
            cell.row_index,
            cell.column_index,
        )

        if (
            position in positions
            or cell.missing
            or cell.bbox is None
            or not (
                0 <= cell.row_index
                < table.row_count
            )
            or not (
                0 <= cell.column_index
                < table.column_count
            )
        ):
            return False

        positions.add(position)

        if cell.row_index == 0:
            header.append(cell)
        else:
            body.append(cell)

    if len(header) != table.column_count:
        return False

    for cell in header:

        if not cell.text.strip():
            return False

        if not cell.source_spans:
            return False

        total, bold = count_styles(cell)

        if not total or bold != total:
            return False

    body_total = 0
    body_bold = 0

    for cell in body:

        if (
            cell.text.strip()
            and not cell.source_spans
        ):
            return False

        total, bold = count_styles(cell)

        body_total += total
        body_bold += bold

    if not body_total:
        return False

    return (
        body_bold / body_total
        <= MAX_BODY_BOLD_RATIO
    )
