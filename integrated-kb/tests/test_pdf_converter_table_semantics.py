import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    TableCell,
    TableRegion,
)

from app.pdf_converter.table_html import (
    render_table,
)


class Inspector(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = []
        self.tags = []
        self.text = []

    def handle_starttag(self, tag, attrs):

        self.tags.append(tag)

        if tag in ("td", "th"):

            self.cells.append(
                (tag, dict(attrs))
            )

    def handle_data(self, data):

        self.text.append(data)


def inspect(html):

    parser = Inspector()

    parser.feed(html)
    parser.close()

    return parser


def cell_html(tag, attribute, value):

    return (
        "<table><tbody><tr>"
        f'<{tag} {attribute}="{value}">'
        f"Content</{tag}>"
        "</tr></tbody></table>"
    )


def make_table():

    return TableRegion(
        page_number=1,
        bbox=BoundingBox(0, 0, 200, 60),
        row_count=2,
        column_count=2,
        cells=[
            TableCell(
                0, 0, "Name",
                BoundingBox(0, 0, 100, 30),
            ),
            TableCell(
                0, 1, "Description",
                BoundingBox(100, 0, 200, 30),
            ),
            TableCell(
                1, 0, "Example",
                BoundingBox(0, 30, 100, 60),
            ),
            TableCell(
                1, 1, "First\nSecond",
                BoundingBox(100, 30, 200, 60),
            ),
        ],
        accepted=True,
    )


class TableSemanticsTests(unittest.TestCase):

    def test_valid_scope_values(self):

        for value in (
            "row",
            "col",
            "rowgroup",
            "colgroup",
        ):

            with self.subTest(value=value):

                parser = inspect(
                    clean(cell_html(
                        "th", "scope", value
                    ))
                )

                self.assertEqual(
                    parser.cells[0][1]["scope"],
                    value,
                )

    def test_invalid_scope_values(self):

        for value in (
            "",
            "invalid",
            "COL",
            " col",
            "javascript:alert(1)",
        ):

            with self.subTest(value=value):

                parser = inspect(
                    clean(cell_html(
                        "th", "scope", value
                    ))
                )

                self.assertNotIn(
                    "scope",
                    parser.cells[0][1],
                )

    def test_scope_not_allowed_on_td(self):

        parser = inspect(
            clean(cell_html(
                "td", "scope", "col"
            ))
        )

        self.assertNotIn(
            "scope",
            parser.cells[0][1],
        )

    def test_valid_colspan(self):

        for tag in ("td", "th"):

            for value in ("1", "2", "10", "100"):

                with self.subTest(
                    tag=tag, value=value
                ):

                    parser = inspect(
                        clean(cell_html(
                            tag, "colspan", value
                        ))
                    )

                    self.assertEqual(
                        parser.cells[0][1]["colspan"],
                        value,
                    )

    def test_valid_rowspan(self):

        for tag in ("td", "th"):

            for value in ("1", "2", "10", "100"):

                with self.subTest(
                    tag=tag, value=value
                ):

                    parser = inspect(
                        clean(cell_html(
                            tag, "rowspan", value
                        ))
                    )

                    self.assertEqual(
                        parser.cells[0][1]["rowspan"],
                        value,
                    )

    def test_invalid_span_values(self):

        invalid = (
            "",
            "0",
            "-1",
            "+2",
            "01",
            "1.5",
            "1e2",
            "101",
            "999",
            "999999999999",
            " 2",
            "2 ",
            "２",
            "NaN",
            "Infinity",
            "javascript:alert(1)",
        )

        for tag in ("td", "th"):

            for attribute in (
                "rowspan", "colspan"
            ):

                for value in invalid:

                    with self.subTest(
                        tag=tag,
                        attribute=attribute,
                        value=value,
                    ):

                        parser = inspect(
                            clean(cell_html(
                                tag,
                                attribute,
                                value,
                            ))
                        )

                        self.assertNotIn(
                            attribute,
                            parser.cells[0][1],
                        )

    def test_combined_attributes(self):

        html = (
            "<table><tbody><tr>"
            '<th scope="colgroup" '
            'colspan="2" rowspan="2">'
            "Header</th>"
            "</tr></tbody></table>"
        )

        parser = inspect(clean(html))

        self.assertEqual(
            parser.cells[0][1],
            {
                "scope": "colgroup",
                "colspan": "2",
                "rowspan": "2",
            },
        )

    def test_event_handlers_removed(self):

        html = (
            "<table><tbody><tr>"
            '<td colspan="2" '
            'onclick="alert(1)" '
            'onmouseover="alert(2)">'
            "Text</td>"
            "</tr></tbody></table>"
        )

        parser = inspect(clean(html))

        self.assertEqual(
            parser.cells[0][1],
            {"colspan": "2"},
        )

    def test_arbitrary_styles_removed(self):

        html = (
            "<table><tbody><tr>"
            '<td rowspan="2" '
            'style="position:fixed" '
            'class="unknown" id="unknown">'
            "Text</td>"
            "</tr></tbody></table>"
        )

        parser = inspect(clean(html))

        self.assertEqual(
            parser.cells[0][1],
            {"rowspan": "2"},
        )

    def test_attributes_not_allowed_on_other_tags(self):

        html = (
            '<p colspan="2" rowspan="3" '
            'scope="col">Text</p>'
        )

        self.assertEqual(
            clean(html),
            "<p>Text</p>",
        )

    def test_generated_header_preserved(self):

        html = render_table(
            make_table(),
            first_row_header=True,
        )

        sanitized = clean(html)

        self.assertEqual(
            sanitized,
            html,
        )

        parser = inspect(sanitized)

        self.assertEqual(
            parser.cells[:2],
            [
                ("th", {"scope": "col"}),
                ("th", {"scope": "col"}),
            ],
        )

    def test_regular_table_unchanged(self):

        html = render_table(make_table())

        self.assertEqual(
            clean(html),
            html,
        )

    def test_multiline_cell_preserved(self):

        html = clean(
            render_table(make_table())
        )

        self.assertIn(
            "First<br>Second",
            html,
        )

    def test_empty_cell_preserved(self):

        table = make_table()
        table.cells[-1].text = ""

        html = clean(render_table(table))

        self.assertIn(
            "<td></td>",
            html,
        )

        self.assertEqual(
            len(inspect(html).cells),
            4,
        )

    def test_escaped_cell_content(self):

        table = make_table()

        table.cells[-1].text = (
            "<script>alert(1)</script>"
        )

        html = clean(render_table(table))

        parser = inspect(html)

        self.assertNotIn(
            "script",
            parser.tags,
        )

        self.assertIn(
            "<script>alert(1)</script>",
            "".join(parser.text),
        )

    def test_inline_formatting_preserved(self):

        html = (
            "<table><tbody><tr><td>"
            "<strong>Bold</strong> "
            "<em>Italic</em> "
            '<a href="https://example.com">'
            "Link</a>"
            "</td></tr></tbody></table>"
        )

        self.assertEqual(
            clean(html),
            html,
        )

    def test_sanitizer_idempotence(self):

        html = (
            "<table><tbody><tr>"
            '<th scope="col" colspan="2" '
            'onclick="alert(1)">Header</th>'
            "</tr></tbody></table>"
        )

        sanitized = clean(html)

        self.assertEqual(
            clean(sanitized),
            sanitized,
        )


if __name__ == "__main__":
    unittest.main()
