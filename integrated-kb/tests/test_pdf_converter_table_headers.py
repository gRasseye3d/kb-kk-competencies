import unittest

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
    TextSpan,
)

from app.pdf_converter.table_headers import (
    detect_first_row_header,
)

from app.pdf_converter.table_html import (
    render_table,
)


def make_table():

    cells = []

    values = [
        "Name",
        "Value",
        "Protocol",
        "HTTPS",
        "Port",
        "443",
    ]

    for index, text in enumerate(values):

        row, column = divmod(index, 2)

        x = column * 100
        y = row * 30

        cells.append(
            TableCell(
                row_index=row,
                column_index=column,
                text=text,
                bbox=BoundingBox(
                    x, y, x + 100, y + 30
                ),
                source_spans=[
                    TextSpan(
                        text=text,
                        bbox=BoundingBox(
                            x + 5, y + 5,
                            x + 70, y + 15
                        ),
                        font_name="Helvetica",
                        font_size=10,
                        bold=row == 0,
                    )
                ],
            )
        )

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(0, 0, 200, 90),
        row_count=3,
        column_count=2,
        cells=cells,
        accepted=True,
    )


class TableHeaderTests(unittest.TestCase):

    def test_valid_header(self):

        self.assertTrue(
            detect_first_row_header(
                make_table()
            )
        )

    def test_plain_first_row(self):

        table = make_table()

        for cell in table.cells[:2]:
            cell.source_spans[0].bold = False

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_partial_header(self):

        table = make_table()

        table.cells[1].source_spans[0].bold = False

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_all_bold_table(self):

        table = make_table()

        for cell in table.cells:
            cell.source_spans[0].bold = True

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_empty_header_cell(self):

        table = make_table()

        table.cells[0].text = ""
        table.cells[0].source_spans = []

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_missing_header_spans(self):

        table = make_table()
        table.cells[0].source_spans = []

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_missing_body_spans(self):

        table = make_table()
        table.cells[2].source_spans = []

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_mismatched_header_text(self):

        table = make_table()
        table.cells[0].text = "Other text"

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_invalid_geometry(self):

        table = make_table()
        table.cells[0].bbox = None

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_duplicate_position(self):

        table = make_table()
        table.cells[1].column_index = 0

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_unaccepted_table(self):

        table = make_table()
        table.accepted = False

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_single_row(self):

        table = make_table()
        table.row_count = 1
        table.cells = table.cells[:2]

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_empty_body(self):

        table = make_table()

        for cell in table.cells[2:]:
            cell.text = ""
            cell.source_spans = []

        self.assertFalse(
            detect_first_row_header(table)
        )

    def test_small_bold_body_fragment(self):

        table = make_table()
        table.cells[-1].source_spans[0].bold = True

        self.assertTrue(
            detect_first_row_header(table)
        )

    def test_html_header(self):

        table = make_table()

        html = render_table(
            table,
            first_row_header=detect_first_row_header(
                table
            ),
        )

        self.assertIn("<thead>", html)
        self.assertIn("</thead>", html)
        self.assertEqual(
            html.count('<th scope="col">'),
            2,
        )
        self.assertEqual(html.count("<td>"), 4)
        self.assertEqual(clean(html), html)

    def test_no_mutation(self):

        table = make_table()
        before = repr(table)

        detect_first_row_header(table)

        self.assertEqual(repr(table), before)


if __name__ == "__main__":
    unittest.main()
