"""Conservative extraction of PDF table regions."""

from pathlib import Path

import pdfplumber

from .models import (
    BoundingBox,
    TableCell,
    TableRegion,
    TableDetectionResult,
)

from .extractor import (
    validate_pdf,
    MAX_PAGES,
)

from .exceptions import PDFLimitError
from .table_grid import valid_grid


MIN_ROWS = 2
MIN_COLUMNS = 2
MIN_NONEMPTY_CELLS = 4
MIN_FILL_RATIO = 0.65

MAX_TABLES = 1000
MAX_TOTAL_CELLS = 100000
MAX_TABLE_CELLS = 10000

TABLE_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 3,
    "join_tolerance": 3,
    "intersection_tolerance": 3,
}


def make_bbox(value):

    if value is None:
        return None

    return BoundingBox(
        x0=float(value[0]),
        top=float(value[1]),
        x1=float(value[2]),
        bottom=float(value[3]),
    )


def assess_table(
    table: TableRegion,
) -> TableRegion:

    nonempty = sum(
        1
        for cell in table.cells
        if cell.text.strip()
    )

    total_slots = (
        table.row_count
        * table.column_count
    )

    table.fill_ratio = (
        nonempty / len(table.cells)
        if table.cells else 0.0
    )

    if table.row_count < MIN_ROWS:

        table.reason = "Too few rows"

    elif table.column_count < MIN_COLUMNS:

        table.reason = "Too few columns"

    elif nonempty < MIN_NONEMPTY_CELLS:

        table.reason = "Too few nonempty cells"

    elif table.fill_ratio < MIN_FILL_RATIO:

        table.reason = "Low cell fill ratio"

    elif not valid_grid(table):

        table.reason = (
            "Irregular or merged cell geometry"
        )

    else:

        table.accepted = True
        table.reason = (
            "Consistent rectangular table"
        )

    return table


def extract_table(
    candidate,
    page_number: int,
) -> TableRegion:

    physical = list(candidate.cells)

    xs = sorted({
        value
        for box in physical
        for value in (box[0], box[2])
    })

    ys = sorted({
        value
        for box in physical
        for value in (box[1], box[3])
    })

    rows = max(0, len(ys) - 1)
    columns = max(0, len(xs) - 1)

    if rows * columns > MAX_TABLE_CELLS:
        raise PDFLimitError(
            "Table cell limit exceeded"
        )

    text_rows = candidate.extract(
        x_tolerance=2,
        y_tolerance=3,
    )

    cells = []
    seen = set()
    invalid = False

    for row_index, geometry_row in enumerate(
        candidate.rows
    ):

        values = (
            text_rows[row_index]
            if row_index < len(text_rows)
            else []
        )

        for column_index, coordinates in enumerate(
            geometry_row.cells
        ):

            value = (
                values[column_index]
                if column_index < len(values)
                else None
            )

            if coordinates is None:

                if value is not None and str(value).strip():
                    invalid = True

                continue

            box = tuple(coordinates)

            if box in seen:
                invalid = True
                continue

            seen.add(box)

            x0, top, x1, bottom = box

            row = ys.index(top)
            column = xs.index(x0)

            cells.append(
                TableCell(
                    row_index=row,
                    column_index=column,
                    text=(
                        str(value).strip()
                        if value is not None
                        else ""
                    ),
                    bbox=make_bbox(box),
                    rowspan=ys.index(bottom) - row,
                    colspan=xs.index(x1) - column,
                )
            )

    table = TableRegion(
        page_number=page_number,
        bbox=make_bbox(candidate.bbox),
        row_count=rows,
        column_count=columns,
        cells=cells,
    )

    if invalid or seen != set(map(tuple, physical)):

        table.reason = "Inconsistent physical cells"
        return table

    return assess_table(table)


def extract_document_tables(
    source: str | Path,
) -> TableDetectionResult:

    path = Path(source)

    validate_pdf(path)

    result = TableDetectionResult(
        filename=path.name,
    )

    total_tables = 0
    total_cells = 0

    with pdfplumber.open(path) as pdf:

        if len(pdf.pages) > MAX_PAGES:
            raise PDFLimitError(
                "PDF page limit exceeded"
            )

        for page in pdf.pages:

            try:

                candidates = page.find_tables(
                    table_settings=TABLE_SETTINGS,
                )

                total_tables += len(candidates)

                if total_tables > MAX_TABLES:

                    raise PDFLimitError(
                        "PDF table limit exceeded"
                    )

                for candidate in candidates:

                    table = extract_table(
                        candidate,
                        page.page_number,
                    )

                    total_cells += len(table.cells)

                    if total_cells > MAX_TOTAL_CELLS:

                        raise PDFLimitError(
                            "Total table cell limit exceeded"
                        )

                    if table.accepted:

                        result.tables.append(table)

                    else:

                        result.rejected.append(table)

            finally:

                page.close()

    if result.rejected:

        result.warnings.append(
            f"Uncertain table candidates: "
            f"{len(result.rejected)}"
        )

    return result
