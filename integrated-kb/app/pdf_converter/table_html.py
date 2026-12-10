"""Safe semantic HTML rendering for extracted PDF tables."""

from html import escape

from .models import TableRegion
from .table_grid import valid_grid
from .table_formatting import render_formatted_cell


def render_cell_text(text: str) -> str:
    """Escape source text and preserve line breaks."""

    normalized = (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
    )

    return "<br>".join(
        escape(line)
        for line in normalized.split("\n")
    )


def validate_table_geometry(
    table: TableRegion,
) -> None:

    if not table.accepted:
        raise ValueError(
            "Cannot render an unaccepted table"
        )

    if table.row_count < 1 or table.column_count < 1:
        raise ValueError(
            "Invalid table dimensions"
        )

    if not valid_grid(table):

        raise ValueError(
            "Invalid table grid geometry"
        )


def render_table(
    table: TableRegion,
    first_row_header: bool = False,
) -> str:
    """Render a rectangular table without losing cells."""

    validate_table_geometry(table)

    # Do not split a vertical merge between
    # thead and tbody.
    if first_row_header and any(
        cell.row_index == 0 and cell.rowspan > 1
        for cell in table.cells
    ):
        first_row_header = False


    cells = {
        (
            cell.row_index,
            cell.column_index,
        ): cell
        for cell in table.cells
    }

    parts = ["<table>"]

    def render_row(
        row_index: int,
        header: bool = False,
    ) -> str:

        row = ["<tr>"]

        for column_index in range(
            table.column_count
        ):

            cell = cells.get((
                row_index,
                column_index,
            ))

            if cell is None:
                continue

            attributes = ""

            if cell.rowspan > 1:
                attributes += f' rowspan="{cell.rowspan}"'

            if cell.colspan > 1:
                attributes += f' colspan="{cell.colspan}"'

            if any(
                span.bold or span.italic or span.href
                for span in cell.source_spans
            ):
                content = render_formatted_cell(cell)
            else:
                content = render_cell_text(cell.text)

            if header:

                row.append(
                    f'<th scope="col"{attributes}>'
                    f"{content}</th>"
                )

            else:

                row.append(
                    f"<td{attributes}>{content}</td>"
                )

        row.append("</tr>")

        return "".join(row)

    body_start = 0

    if first_row_header:

        parts.append("<thead>")

        parts.append(
            render_row(0, header=True)
        )

        parts.append("</thead>")

        body_start = 1

    parts.append("<tbody>")

    for row_index in range(
        body_start,
        table.row_count,
    ):

        parts.append(
            render_row(row_index)
        )

    parts.append("</tbody>")
    parts.append("</table>")

    return "\n".join(parts)
