"""Regression tests for table filtering and article structure."""

import unittest

from unittest.mock import patch

from app.pdf_converter.models import (
    BoundingBox,
    TextSpan,
    TextLine,
    StructuredLine,
    ContentBlock,
    PageContent,
    PDFDocument,
    TableCell,
    TableRegion,
    ReadingOrderResult,
)

from app.pdf_converter.image_optimizer import (
    ImagePlacement,
)

from app.pdf_converter.table_filter import (
    filter_table_text,
)

from app.pdf_converter.article_builder import (
    build_article_structure,
)

from app.pdf_converter.article_html import (
    render_article,
)


def make_line(text, x0, top, x1, bottom):

    bbox = BoundingBox(
        x0, top, x1, bottom
    )

    span = TextSpan(
        text=text,
        bbox=bbox,
        font_name="Helvetica",
        font_size=10.0,
    )

    line = TextLine(
        page_number=1,
        text=text,
        bbox=bbox,
        spans=[span],
        font_size=10.0,
    )

    return StructuredLine(
        line=line,
        kind="paragraph",
    )


def make_table():

    cells = [
        TableCell(
            row_index=0,
            column_index=0,
            text="Alpha",
            bbox=BoundingBox(
                40, 100, 140, 120
            ),
        ),
        TableCell(
            row_index=0,
            column_index=1,
            text="Beta",
            bbox=BoundingBox(
                140, 100, 240, 120
            ),
        ),
        TableCell(
            row_index=1,
            column_index=0,
            text="Gamma",
            bbox=BoundingBox(
                40, 120, 140, 140
            ),
        ),
        TableCell(
            row_index=1,
            column_index=1,
            text="Delta",
            bbox=BoundingBox(
                140, 120, 240, 140
            ),
        ),
    ]

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(
            40, 100, 240, 140
        ),
        row_count=2,
        column_count=2,
        cells=cells,
        accepted=True,
        fill_ratio=1.0,
    )


def make_table_lines():

    return [
        make_line(
            "Alpha", 45, 104, 85, 114
        ),
        make_line(
            "Beta", 145, 104, 185, 114
        ),
        make_line(
            "Gamma", 45, 124, 85, 134
        ),
        make_line(
            "Delta", 145, 124, 185, 134
        ),
    ]


def make_image(
    page_number=1,
    top=100,
    bottom=140,
):

    return ImagePlacement(
        page_number=page_number,
        image_number=1,
        bbox=BoundingBox(
            40, top, 240, bottom
        ),
        asset_filename=(
            "a" * 64 + ".png"
        ),
        width=400,
        height=80,
    )


def make_document():

    return PDFDocument(
        filename="document.pdf",
        page_count=1,
        pages=[
            PageContent(
                number=1,
                width=612,
                height=792,
            )
        ],
    )


def build_article(
    lines,
    tables=None,
    images=None,
    mode="visual",
):

    ordered = ReadingOrderResult(
        page_number=1,
        mode=mode,
        lines=lines,
    )

    with patch(
        "app.pdf_converter.article_builder."
        "restore_document_order",
        return_value=[ordered],
    ):

        return build_article_structure(
            make_document(),
            tables or [],
            images or [],
        )


class TableFilterTests(unittest.TestCase):

    def test_matching_table_text(self):

        lines = make_table_lines()

        result = filter_table_text(
            lines,
            [make_table()],
        )

        self.assertEqual(
            len(result.lines), 0
        )

        self.assertEqual(
            len(result.excluded), 4
        )

        self.assertEqual(
            len(result.tables), 1
        )

    def test_mismatched_table_text(self):

        lines = make_table_lines()

        table = make_table()

        table.cells[0].text = (
            "Incorrect content"
        )

        result = filter_table_text(
            lines,
            [table],
        )

        self.assertEqual(
            len(result.lines), 4
        )

        self.assertEqual(
            len(result.excluded), 0
        )

        self.assertEqual(
            len(result.tables), 0
        )

    def test_preserve_external_text(self):

        before = make_line(
            "Before table",
            40, 70, 150, 80,
        )

        after = make_line(
            "After table",
            40, 160, 150, 170,
        )

        lines = [
            before,
            *make_table_lines(),
            after,
        ]

        result = filter_table_text(
            lines,
            [make_table()],
        )

        self.assertEqual(
            result.lines,
            [before, after],
        )

        self.assertEqual(
            len(result.excluded), 4
        )

    def test_no_tables(self):

        lines = make_table_lines()

        result = filter_table_text(
            lines,
            [],
        )

        self.assertEqual(
            result.lines,
            lines,
        )

        self.assertEqual(
            len(result.excluded), 0
        )

    def test_no_matching_lines(self):

        line = make_line(
            "Outside table",
            40, 200, 150, 210,
        )

        result = filter_table_text(
            [line],
            [make_table()],
        )

        self.assertEqual(
            result.lines,
            [line],
        )

        self.assertEqual(
            len(result.tables), 0
        )


class ArticleBuilderTests(unittest.TestCase):

    def test_table_sequence(self):

        lines = [
            make_line(
                "Before table",
                40, 70, 150, 80,
            ),
            *make_table_lines(),
            make_line(
                "After table",
                40, 160, 150, 170,
            ),
        ]

        article = build_article(
            lines,
            tables=[make_table()],
        )

        self.assertEqual(
            [
                block.kind
                for block in article.blocks
            ],
            [
                "paragraph",
                "table",
                "paragraph",
            ],
        )

        self.assertEqual(
            article.source_line_count, 6
        )

        self.assertEqual(
            article.preserved_line_count, 2
        )

        self.assertEqual(
            article.replaced_table_line_count,
            4,
        )

    def test_table_text_not_duplicated(self):

        article = build_article(
            make_table_lines(),
            tables=[make_table()],
        )

        html = render_article(article)

        self.assertEqual(
            html.count("<table>"), 1
        )

        for text in (
            "Alpha",
            "Beta",
            "Gamma",
            "Delta",
        ):

            self.assertEqual(
                html.count(text), 1
            )

    def test_image_sequence(self):

        lines = [
            make_line(
                "Before image",
                40, 70, 150, 80,
            ),
            make_line(
                "After image",
                40, 160, 150, 170,
            ),
        ]

        article = build_article(
            lines,
            images=[make_image()],
        )

        self.assertEqual(
            [
                block.kind
                for block in article.blocks
            ],
            [
                "paragraph",
                "image",
                "paragraph",
            ],
        )

        self.assertEqual(
            article.image_count, 1
        )

    def test_image_prevents_paragraph_merge(self):

        lines = [
            make_line(
                "First line",
                40, 80, 150, 90,
            ),
            make_line(
                "Second line",
                40, 95, 150, 105,
            ),
        ]

        article = build_article(
            lines,
            images=[
                make_image(
                    top=91,
                    bottom=94,
                )
            ],
        )

        self.assertEqual(
            [
                block.kind
                for block in article.blocks
            ],
            [
                "paragraph",
                "image",
                "paragraph",
            ],
        )

    def test_table_prevents_paragraph_merge(self):

        from app.pdf_converter.table_grid import (
            valid_grid,
        )

        table = make_table()

        table.bbox = BoundingBox(
            40, 91, 240, 97
        )

        for cell in table.cells:

            x = 40 + cell.column_index * 100
            y = 91 + cell.row_index * 3

            cell.bbox = BoundingBox(
                x, y, x + 100, y + 3
            )

        self.assertTrue(valid_grid(table))

        lines = [
            make_line(
                "Before",
                40, 80, 150, 90,
            ),
            *[
                make_line(
                    cell.text,
                    cell.bbox.x0 + 5,
                    cell.bbox.top + 0.5,
                    cell.bbox.x0 + 45,
                    cell.bbox.bottom - 0.5,
                )
                for cell in table.cells
            ],
            make_line(
                "After",
                40, 98, 150, 108,
            ),
        ]

        article = build_article(
            lines,
            tables=[table],
        )

        self.assertEqual(
            [
                block.kind
                for block in article.blocks
            ],
            [
                "paragraph",
                "table",
                "paragraph",
            ],
        )

        self.assertEqual(
            article.blocks[0].content.text,
            "Before",
        )

        self.assertEqual(
            article.blocks[2].content.text,
            "After",
        )

        self.assertEqual(article.table_count, 1)
        self.assertEqual(
            article.replaced_table_line_count, 4
        )


    def test_two_column_order_preserved(self):

        lines = [
            make_line(
                "Left first",
                40, 100, 180, 110,
            ),
            make_line(
                "Left second",
                40, 150, 180, 160,
            ),
            make_line(
                "Right first",
                330, 100, 470, 110,
            ),
            make_line(
                "Right second",
                330, 150, 470, 160,
            ),
        ]

        article = build_article(
            lines,
            mode="two_columns",
        )

        texts = [
            block.content.text
            for block in article.blocks
            if isinstance(
                block.content,
                ContentBlock,
            )
        ]

        self.assertEqual(
            texts,
            [
                "Left first",
                "Left second",
                "Right first",
                "Right second",
            ],
        )

    def test_unknown_image_page(self):

        with self.assertRaises(ValueError):

            build_article(
                [],
                images=[
                    make_image(
                        page_number=99
                    )
                ],
            )

    def test_unknown_table_page(self):

        table = make_table()
        table.page_number = 99

        with self.assertRaises(ValueError):

            build_article(
                [],
                tables=[table],
            )

    def test_filename_title_fallback(self):

        article = build_article([])

        self.assertEqual(
            article.title,
            "document",
        )


if __name__ == "__main__":

    unittest.main()
