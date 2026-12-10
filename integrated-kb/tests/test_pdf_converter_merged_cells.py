import unittest

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
)

from app.pdf_converter.table_grid import valid_grid

from app.pdf_converter.table_html import render_table


def make_table(geometry):

    cells = []

    for index, (r, c, rs, cs) in enumerate(geometry):

        cells.append(
            TableCell(
                row_index=r,
                column_index=c,
                text=f"Cell {index}",
                bbox=BoundingBox(
                    c * 100,
                    r * 30,
                    (c + cs) * 100,
                    (r + rs) * 30,
                ),
                rowspan=rs,
                colspan=cs,
            )
        )

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(0, 0, 300, 90),
        row_count=3,
        column_count=3,
        cells=cells,
        accepted=True,
    )


def combined():

    return make_table([
        (0, 0, 2, 2),
        (0, 2, 1, 1),
        (1, 2, 1, 1),
        (2, 0, 1, 1),
        (2, 1, 1, 1),
        (2, 2, 1, 1),
    ])


class MergedCellTests(unittest.TestCase):

    def test_regular_grid(self):

        table = make_table([
            (r, c, 1, 1)
            for r in range(3)
            for c in range(3)
        ])

        self.assertTrue(valid_grid(table))
        self.assertEqual(
            render_table(table).count("<td>"), 9
        )

    def test_horizontal_merge(self):

        table = make_table(
            [(0, 0, 1, 3)] + [
                (r, c, 1, 1)
                for r in (1, 2)
                for c in range(3)
            ]
        )

        self.assertTrue(valid_grid(table))
        self.assertIn(
            '<td colspan="3">',
            render_table(table),
        )

    def test_vertical_merge(self):

        table = make_table([
            (0, 0, 1, 1),
            (0, 1, 1, 1),
            (0, 2, 1, 1),
            (1, 0, 2, 1),
            (1, 1, 1, 1),
            (1, 2, 1, 1),
            (2, 1, 1, 1),
            (2, 2, 1, 1),
        ])

        self.assertTrue(valid_grid(table))
        self.assertIn(
            '<td rowspan="2">',
            render_table(table),
        )

    def test_combined_merge(self):

        table = combined()

        self.assertTrue(valid_grid(table))

        html = render_table(table)

        self.assertIn(
            '<td rowspan="2" colspan="2">',
            html,
        )

        self.assertEqual(html.count("<td"), 6)
        self.assertEqual(html.count("<tr>"), 3)
        self.assertEqual(html.count("Cell 0"), 1)

    def test_overlap(self):

        table = combined()

        table.cells.append(table.cells[0])

        self.assertFalse(valid_grid(table))

    def test_gap(self):

        table = combined()
        table.cells.pop()

        self.assertFalse(valid_grid(table))

    def test_out_of_bounds(self):

        table = combined()
        table.cells[0].colspan = 4

        self.assertFalse(valid_grid(table))

    def test_zero_span(self):

        table = combined()
        table.cells[0].rowspan = 0

        self.assertFalse(valid_grid(table))

    def test_negative_span(self):

        table = combined()
        table.cells[0].colspan = -1

        self.assertFalse(valid_grid(table))

    def test_inconsistent_coordinates(self):

        table = combined()

        table.cells[0].bbox = BoundingBox(
            0, 0, 190, 60
        )

        self.assertFalse(valid_grid(table))

    def test_missing_geometry(self):

        table = combined()
        table.cells[0].bbox = None

        self.assertFalse(valid_grid(table))

    def test_invalid_outer_boundary(self):

        table = combined()

        table.bbox = BoundingBox(
            0, 0, 310, 90
        )

        self.assertFalse(valid_grid(table))

    def test_sanitizer(self):

        html = render_table(combined())

        self.assertEqual(clean(html), html)

    def test_header_boundary(self):

        html = render_table(
            combined(),
            first_row_header=True,
        )

        self.assertNotIn("<thead>", html)
        self.assertIn('rowspan="2"', html)

    def test_invalid_grid_not_rendered(self):

        table = combined()
        table.cells.pop()

        with self.assertRaises(ValueError):
            render_table(table)

    def test_no_mutation(self):

        table = combined()
        before = repr(table)

        valid_grid(table)
        render_table(table)

        self.assertEqual(repr(table), before)


if __name__ == "__main__":
    unittest.main()
