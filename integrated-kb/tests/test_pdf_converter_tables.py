"""Regression tests for PDF table extraction."""

import tempfile
import unittest

from pathlib import Path

from pypdf import PdfWriter

from pypdf.generic import (
    NameObject,
    DictionaryObject,
    DecodedStreamObject,
)

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
)

from app.pdf_converter.tables import (
    assess_table,
    extract_document_tables,
)


def make_table(values):

    rows = len(values)
    columns = len(values[0])

    cells = []

    for r, row in enumerate(values):

        for c, value in enumerate(row):

            cells.append(
                TableCell(
                    row_index=r,
                    column_index=c,
                    text=value or "",
                    bbox=(
                        BoundingBox(
                            c * 100,
                            r * 30,
                            (c + 1) * 100,
                            (r + 1) * 30,
                        )
                        if value is not None
                        else None
                    ),
                    missing=value is None,
                )
            )

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(
            0, 0,
            columns * 100,
            rows * 30,
        ),
        row_count=rows,
        column_count=columns,
        cells=cells,
    )


def make_grid_pdf(path):

    writer = PdfWriter()

    page = writer.add_blank_page(
        width=595,
        height=842,
    )

    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })

    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): writer._add_object(font),
        }),
    })

    commands = ["0.8 w"]

    for x in (50, 150, 250, 350):

        commands.append(
            f"{x} 650 m {x} 740 l S"
        )

    for y in (650, 680, 710, 740):

        commands.append(
            f"50 {y} m 350 {y} l S"
        )

    values = [
        ["Name", "Qty", "Price"],
        ["Item A", "10", "500"],
        ["Item B", "20", "1000"],
    ]

    for r, row in enumerate(values):

        for c, value in enumerate(row):

            x = 60 + c * 100
            y = 720 - r * 30

            commands.append(
                f"BT /F1 10 Tf "
                f"{x} {y} Td "
                f"({value}) Tj ET"
            )

    stream = DecodedStreamObject()

    stream.set_data(
        "\n".join(commands).encode("ascii")
    )

    page[NameObject("/Contents")] = (
        writer._add_object(stream)
    )

    with path.open("wb") as output:

        writer.write(output)


class PDFTableTests(unittest.TestCase):

    def test_accept_rectangular_table(self):

        table = make_table([
            ["Name", "Price"],
            ["Item", "500"],
        ])

        result = assess_table(table)

        self.assertTrue(result.accepted)
        self.assertEqual(result.fill_ratio, 1.0)

    def test_reject_single_column(self):

        table = make_table([
            ["First"],
            ["Second"],
            ["Third"],
            ["Fourth"],
        ])

        self.assertFalse(
            assess_table(table).accepted
        )

    def test_reject_single_row(self):

        table = make_table([
            ["A", "B", "C", "D"],
        ])

        self.assertFalse(
            assess_table(table).accepted
        )

    def test_reject_sparse_table(self):

        table = make_table([
            ["A", "", ""],
            ["B", "C", "D"],
            ["", "", ""],
        ])

        self.assertFalse(
            assess_table(table).accepted
        )

    def test_reject_merged_cell_geometry(self):

        table = make_table([
            ["A", None, "C"],
            ["D", "E", "F"],
        ])

        self.assertFalse(
            assess_table(table).accepted
        )

    def test_extract_real_grid_geometry(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "grid.pdf"

            make_grid_pdf(path)

            result = extract_document_tables(path)

            self.assertEqual(len(result.tables), 1)
            self.assertEqual(len(result.rejected), 0)

            table = result.tables[0]

            self.assertEqual(table.row_count, 3)
            self.assertEqual(table.column_count, 3)
            self.assertEqual(len(table.cells), 9)

            self.assertEqual(
                [cell.text for cell in table.cells],
                [
                    "Name", "Qty", "Price",
                    "Item A", "10", "500",
                    "Item B", "20", "1000",
                ],
            )

            for cell in table.cells:

                self.assertIsNotNone(cell.bbox)
                self.assertFalse(cell.missing)

    def test_document_without_tables(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "blank.pdf"

            writer = PdfWriter()

            writer.add_blank_page(
                width=595,
                height=842,
            )

            with path.open("wb") as output:

                writer.write(output)

            result = extract_document_tables(path)

            self.assertEqual(result.tables, [])
            self.assertEqual(result.rejected, [])


if __name__ == "__main__":
    unittest.main()
