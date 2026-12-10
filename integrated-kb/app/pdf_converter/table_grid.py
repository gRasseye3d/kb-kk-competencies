"""Validate rectangular grids with merged cells."""

import math

from .models import TableRegion


MAX_GRID_SLOTS = 10000
MAX_CELL_SPAN = 100
EDGE_TOLERANCE = 0.001


def valid_grid(table: TableRegion) -> bool:

    rows = table.row_count
    columns = table.column_count

    if (
        rows < 1
        or columns < 1
        or rows * columns > MAX_GRID_SLOTS
    ):
        return False

    occupied = set()

    x_edges = {}
    y_edges = {}

    def register(edges, index, value):

        if not math.isfinite(value):
            return False

        if index in edges:
            return abs(
                edges[index] - value
            ) <= EDGE_TOLERANCE

        edges[index] = value
        return True

    for cell in table.cells:

        if cell.missing or cell.bbox is None:
            return False

        r = cell.row_index
        c = cell.column_index

        rs = cell.rowspan
        cs = cell.colspan

        if not all(
            type(value) is int
            for value in (r, c, rs, cs)
        ):
            return False

        if (
            not 1 <= rs <= MAX_CELL_SPAN
            or not 1 <= cs <= MAX_CELL_SPAN
            or r < 0
            or c < 0
            or r + rs > rows
            or c + cs > columns
        ):
            return False

        box = cell.bbox

        if not (
            box.x1 > box.x0
            and box.bottom > box.top
        ):
            return False

        if not all((
            register(x_edges, c, box.x0),
            register(x_edges, c + cs, box.x1),
            register(y_edges, r, box.top),
            register(y_edges, r + rs, box.bottom),
        )):
            return False

        for row in range(r, r + rs):

            for column in range(c, c + cs):

                position = (row, column)

                if position in occupied:
                    return False

                occupied.add(position)

    if len(occupied) != rows * columns:
        return False

    if (
        len(x_edges) != columns + 1
        or len(y_edges) != rows + 1
    ):
        return False

    if any(
        x_edges[i + 1] <= x_edges[i]
        for i in range(columns)
    ):
        return False

    if any(
        y_edges[i + 1] <= y_edges[i]
        for i in range(rows)
    ):
        return False

    outer = table.bbox

    return all(
        math.isfinite(value)
        and abs(value - expected) <= EDGE_TOLERANCE
        for value, expected in (
            (outer.x0, x_edges[0]),
            (outer.x1, x_edges[columns]),
            (outer.top, y_edges[0]),
            (outer.bottom, y_edges[rows]),
        )
    )
