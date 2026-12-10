"""Regression tests for semantic PDF table HTML."""

import unittest

from html.parser import HTMLParser
from collections import Counter

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
)

from app.pdf_converter.table_html import (
    render_cell_text,
    render_table,
)


def make_table(values):

    row_count = len(values)
    column_count = len(values[0])

    cells = []

    for r, row in enumerate(values):

        for c, text in enumerate(row):

            cells.append(
                TableCell(
                    row_index=r,
                    column_index=c,
                    text=text,
                    bbox=BoundingBox(
                        c * 100,
                        r * 30,
                        (c + 1) * 100,
                        (r + 1) * 30,
                    ),
                )
            )

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(
            0,
            0,
            column_count * 100,
            row_count * 30,
        ),
        row_count=row_count,
        column_count=column_count,
        cells=cells,
        accepted=True,
    )


class TagCounter(HTMLParser):

    def __init__(self):
        super().__init__()
        self.tags = Counter()

    def handle_starttag(self, tag, attrs):
        self.tags[tag] += 1


class PDFTableHTMLTests(unittest.TestCase):

    def test_rectangular_table(self):

        table = make_table([
            ["Name", "Qty", "Price"],
            ["Item A", "10", "500"],
            ["Item B", "20", "1000"],
        ])

        html = render_table(table)

        parser = TagCounter()
        parser.feed(html)
        parser.close()

        self.assertEqual(
            parser.tags["table"], 1
        )

        self.assertEqual(
            parser.tags["tr"], 3
        )

        self.assertEqual(
            parser.tags["td"], 9
        )

        self.assertEqual(
            parser.tags["th"], 0
        )

    def test_explicit_header_row(self):

        table = make_table([
            ["Name", "Price"],
            ["Item", "500"],
        ])

        html = render_table(
            table,
            first_row_header=True,
        )

        self.assertIn("<thead>", html)

        self.assertIn(
            '<th scope="col">Name</th>',
            html,
        )

        self.assertIn(
            "<td>Item</td>",
            html,
        )

    def test_cyrillic_text(self):

        table = make_table([
            ["Наименование", "Цена"],
            ["Товар", "500"],
        ])

        html = render_table(table)

        self.assertIn(
            "<td>Наименование</td>",
            html,
        )

        self.assertIn(
            "<td>Товар</td>",
            html,
        )

    def test_multiline_cell(self):

        self.assertEqual(
            render_cell_text(
                "Первая строка\r\nВторая строка"
            ),
            "Первая строка<br>Вторая строка",
        )

    def test_empty_cell(self):

        table = make_table([
            ["Name", ""],
            ["Item", "500"],
        ])

        self.assertIn(
            "<td></td>",
            render_table(table),
        )

    def test_html_escaping(self):

        table = make_table([
            ["<script>alert(1)</script>", "A&B"],
            ["<img src=x onerror=alert(1)>", "500"],
        ])

        html = render_table(table)

        self.assertNotIn("<script>", html)
        self.assertNotIn("<img", html)

        self.assertIn(
            "&lt;script&gt;",
            html,
        )

        self.assertIn(
            "A&amp;B",
            html,
        )

    def test_rejected_table(self):

        table = make_table([
            ["A", "B"],
            ["C", "D"],
        ])

        table.accepted = False

        with self.assertRaises(ValueError):
            render_table(table)

    def test_duplicate_cell_position(self):

        table = make_table([
            ["A", "B"],
            ["C", "D"],
        ])

        table.cells[1].column_index = 0

        with self.assertRaises(ValueError):
            render_table(table)

    def test_missing_cell(self):

        table = make_table([
            ["A", "B"],
            ["C", "D"],
        ])

        table.cells.pop()

        with self.assertRaises(ValueError):
            render_table(table)

    def test_cell_order_independence(self):

        table = make_table([
            ["A", "B"],
            ["C", "D"],
        ])

        expected = render_table(table)

        table.cells.reverse()

        self.assertEqual(
            render_table(table),
            expected,
        )

    def test_invalid_cell_coordinates(self):

        table = make_table([
            ["A", "B"],
            ["C", "D"],
        ])

        table.cells[0].row_index = -1

        with self.assertRaises(ValueError):
            render_table(table)


if __name__ == "__main__":
    unittest.main()
