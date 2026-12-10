import unittest

from dataclasses import replace

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
    TextSpan,
)

from app.pdf_converter.table_cell_validation import (
    normalize_cell_text,
    validate_table_cells,
)


def make_table():

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(0, 0, 200, 60),
        row_count=2,
        column_count=2,
        cells=[
            TableCell(
                0, 0, "Alpha",
                BoundingBox(0, 0, 100, 30),
            ),
            TableCell(
                0, 1, "Beta",
                BoundingBox(100, 0, 200, 30),
            ),
            TableCell(
                1, 0, "Gamma",
                BoundingBox(0, 30, 100, 60),
            ),
            TableCell(
                1, 1, "Delta",
                BoundingBox(100, 30, 200, 60),
            ),
        ],
        accepted=True,
    )


def span(text, x, y, width=35):

    return TextSpan(
        text=text,
        bbox=BoundingBox(
            x, y, x + width, y + 10
        ),
        font_name="Helvetica",
        font_size=10,
    )


def make_spans():

    return [
        span("Alpha", 5, 5),
        span("Beta", 105, 5),
        span("Gamma", 5, 35),
        span("Delta", 105, 35),
    ]


class TableCellValidationTests(unittest.TestCase):

    def test_valid_table(self):

        result = validate_table_cells(
            make_table(),
            make_spans(),
        )

        self.assertTrue(result.accepted)
        self.assertEqual(result.checked_cells, 4)
        self.assertEqual(result.assigned_spans, 4)

    def test_swapped_cells(self):

        table = make_table()

        table.cells[0].text = "Beta"
        table.cells[1].text = "Alpha"

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_reordered_characters(self):

        table = make_table()
        table.cells[0].text = "Aplha"

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_missing_text(self):

        self.assertFalse(
            validate_table_cells(
                make_table(),
                make_spans()[:-1],
            ).accepted
        )

    def test_extra_text(self):

        spans = make_spans()
        spans.append(span("Extra", 50, 5))

        self.assertFalse(
            validate_table_cells(
                make_table(),
                spans,
            ).accepted
        )

    def test_empty_cell(self):

        table = make_table()
        table.cells[-1].text = ""

        self.assertTrue(
            validate_table_cells(
                table,
                make_spans()[:-1],
            ).accepted
        )

    def test_empty_source(self):

        self.assertFalse(
            validate_table_cells(
                make_table(),
                [],
            ).accepted
        )

    def test_crossing_cell_boundary(self):

        spans = make_spans()

        spans[0] = span(
            "Alpha", 85, 5, 30
        )

        self.assertFalse(
            validate_table_cells(
                make_table(),
                spans,
            ).accepted
        )

    def test_crossing_table_boundary(self):

        spans = make_spans()

        spans[0] = span(
            "Alpha", -10, 5
        )

        self.assertFalse(
            validate_table_cells(
                make_table(),
                spans,
            ).accepted
        )

    def test_ambiguous_geometry(self):

        table = make_table()

        table.cells[1].bbox = (
            table.cells[0].bbox
        )

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_missing_geometry(self):

        table = make_table()
        table.cells[0].bbox = None

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_duplicate_position(self):

        table = make_table()
        table.cells[1].column_index = 0

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_invalid_dimensions(self):

        table = make_table()
        table.row_count = 3

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_unaccepted_table(self):

        table = make_table()
        table.accepted = False

        self.assertFalse(
            validate_table_cells(
                table,
                make_spans(),
            ).accepted
        )

    def test_multiline_cell(self):

        table = make_table()
        table.cells[0].text = "First\nSecond"

        spans = make_spans()[1:]

        spans.extend([
            span("Second", 5, 17),
            span("First", 5, 3),
        ])

        self.assertTrue(
            validate_table_cells(
                table,
                spans,
            ).accepted
        )

    def test_horizontal_word_order(self):

        table = make_table()
        table.cells[0].text = "First Second"

        spans = make_spans()[1:]

        spans.extend([
            span("Second", 45, 5),
            span("First", 5, 5),
        ])

        self.assertTrue(
            validate_table_cells(
                table,
                spans,
            ).accepted
        )

    def test_whitespace_normalization(self):

        self.assertEqual(
            normalize_cell_text(" A \n B\tC "),
            "ABC",
        )

    def test_unicode_normalization(self):

        self.assertEqual(
            normalize_cell_text("e\u0301"),
            normalize_cell_text("\u00e9"),
        )

    def test_invalid_span_geometry(self):

        spans = make_spans()

        spans[0] = replace(
            spans[0],
            bbox=BoundingBox(
                float("nan"), 5, 40, 15
            ),
        )

        self.assertFalse(
            validate_table_cells(
                make_table(),
                spans,
            ).accepted
        )

    def test_no_source_mutation(self):

        table = make_table()
        spans = make_spans()

        before = repr((table, spans))

        validate_table_cells(
            table,
            spans,
        )

        self.assertEqual(
            repr((table, spans)),
            before,
        )


if __name__ == "__main__":

    unittest.main()
