import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
    TextSpan,
)

from app.pdf_converter.table_formatting import (
    attach_cell_spans,
    build_cell_runs,
    render_formatted_cell,
)

from app.pdf_converter.table_html import render_table


def span(
    text,
    x=5,
    y=5,
    bold=False,
    italic=False,
    href=None,
):

    return TextSpan(
        text=text,
        bbox=BoundingBox(
            x, y, x + 25, y + 10
        ),
        font_name="Helvetica",
        font_size=10,
        bold=bold,
        italic=italic,
        href=href,
    )


def cell(text, spans):

    return TableCell(
        row_index=0,
        column_index=0,
        text=text,
        bbox=BoundingBox(0, 0, 200, 100),
        source_spans=spans,
    )


class TableFormattingTests(unittest.TestCase):

    def test_plain_text(self):

        self.assertEqual(
            render_formatted_cell(
                cell("Plain text", [])
            ),
            "Plain text",
        )

    def test_bold(self):

        self.assertEqual(
            render_formatted_cell(
                cell("Bold", [
                    span("Bold", bold=True)
                ])
            ),
            "<strong>Bold</strong>",
        )

    def test_italic(self):

        self.assertEqual(
            render_formatted_cell(
                cell("Italic", [
                    span("Italic", italic=True)
                ])
            ),
            "<em>Italic</em>",
        )

    def test_combined_styles(self):

        html = render_formatted_cell(
            cell("Both", [
                span(
                    "Both",
                    bold=True,
                    italic=True,
                )
            ])
        )

        self.assertIn("<strong>", html)
        self.assertIn("<em>", html)
        self.assertIn("Both", html)

    def test_hyperlink(self):

        self.assertEqual(
            render_formatted_cell(
                cell("Link", [
                    span(
                        "Link",
                        href="https://example.com",
                    )
                ])
            ),
            '<a href="https://example.com">Link</a>',
        )

    def test_unsafe_hyperlink(self):

        self.assertEqual(
            render_formatted_cell(
                cell("Link", [
                    span(
                        "Link",
                        href="javascript:alert(1)",
                    )
                ])
            ),
            "Link",
        )

    def test_mixed_styles(self):

        html = render_formatted_cell(
            cell("Bold normal", [
                span("Bold", bold=True),
                span("normal", x=40),
            ])
        )

        self.assertEqual(
            html,
            "<strong>Bold</strong> normal",
        )

    def test_multiline(self):

        html = render_formatted_cell(
            cell("First\nSecond", [
                span("First", bold=True),
                span("Second", y=25, italic=True),
            ])
        )

        self.assertEqual(
            html,
            "<strong>First</strong>"
            "<br><em>Second</em>",
        )

    def test_original_spaces(self):

        runs = build_cell_runs(
            cell("First   Second", [
                span("First", bold=True),
                span("Second", x=40),
            ])
        )

        self.assertEqual(
            "".join(run.text for run in runs),
            "First   Second",
        )

    def test_missing_text_fallback(self):

        self.assertEqual(
            render_formatted_cell(
                cell("First Second", [
                    span("First", bold=True)
                ])
            ),
            "First Second",
        )

    def test_wrong_order_fallback(self):

        self.assertEqual(
            render_formatted_cell(
                cell("First Second", [
                    span("Second", bold=True),
                    span("First", x=40),
                ])
            ),
            "First Second",
        )

    def test_extra_text_fallback(self):

        self.assertEqual(
            render_formatted_cell(
                cell("First", [
                    span("First", bold=True),
                    span("Extra", x=40),
                ])
            ),
            "First",
        )

    def test_html_escaping(self):

        html = render_formatted_cell(
            cell("<script>", [
                span("<script>", bold=True)
            ])
        )

        self.assertEqual(
            html,
            "<strong>&lt;script&gt;</strong>",
        )

    def test_empty_cell(self):

        self.assertEqual(
            render_formatted_cell(cell("", [])),
            "",
        )

    def test_attachment_without_mutation(self):

        original = cell("Bold", [])

        table = TableRegion(
            page_number=1,
            bbox=original.bbox,
            row_count=1,
            column_count=1,
            cells=[original],
            accepted=True,
        )

        updated = attach_cell_spans(
            table,
            [span("Bold", bold=True)],
        )

        self.assertEqual(
            original.source_spans,
            [],
        )

        self.assertEqual(
            len(updated.cells[0].source_spans),
            1,
        )

        self.assertIsNot(updated, table)

    def test_render_table_integration(self):

        formatted = cell("Bold", [
            span("Bold", bold=True)
        ])

        table = TableRegion(
            page_number=1,
            bbox=formatted.bbox,
            row_count=1,
            column_count=1,
            cells=[formatted],
            accepted=True,
        )

        html = render_table(table)

        self.assertIn(
            "<td><strong>Bold</strong></td>",
            html,
        )

        self.assertEqual(clean(html), html)


if __name__ == "__main__":
    unittest.main()
