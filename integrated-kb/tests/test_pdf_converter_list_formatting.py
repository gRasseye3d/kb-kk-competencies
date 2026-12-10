"""Regression tests for formatting inside PDF lists."""

import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    ContentBlock,
    ListBlock,
    ListItem,
    StructuredLine,
    TextLine,
    TextSpan,
)

from app.pdf_converter.inline_formatting import (
    render_list_item_text,
)

from app.pdf_converter.html_builder import render_list

from app.pdf_converter.lists import reconstruct_lists


class TextInspector(HTMLParser):

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


class ListFormattingTests(unittest.TestCase):

    def make_block(
        self,
        rows,
        left=40,
        top=100,
    ):

        lines = []

        for index, row in enumerate(rows):

            y = top + index * 14
            x = float(left)
            spans = []

            for word, bold, italic in row:

                width = max(len(word), 1) * 5

                spans.append(
                    TextSpan(
                        text=word,
                        bbox=BoundingBox(
                            x, y,
                            x + width, y + 10,
                        ),
                        font_name="TestFont",
                        font_size=10,
                        bold=bold,
                        italic=italic,
                    )
                )

                x += width + 3

            line = TextLine(
                page_number=1,
                text=" ".join(
                    word for word, _, _ in row
                ),
                bbox=BoundingBox(
                    left, y, x, y + 10
                ),
                spans=spans,
                font_size=10,
            )

            lines.append(
                StructuredLine(line=line)
            )

        return ContentBlock(
            page_number=1,
            kind="paragraph",
            text=" ".join(
                item.line.text.strip()
                for item in lines
                if item.line.text.strip()
            ),
            bbox=BoundingBox(
                left,
                top,
                left + 200,
                top + (len(lines) - 1) * 14 + 10,
            ),
            lines=lines,
            font_size=10,
        )

    def make_item(
        self,
        marker,
        words,
        ordinal=None,
        marker_bold=False,
        marker_italic=False,
    ):

        source = self.make_block([
            [
                (marker, marker_bold, marker_italic),
                *words,
            ]
        ])

        return ListItem(
            marker=marker,
            text=" ".join(
                word for word, _, _ in words
            ),
            source=source,
            ordinal=ordinal,
        )

    def assert_item(self, item, expected):

        html = render_list_item_text(item)

        self.assertEqual(html, expected)

        parser = TextInspector()
        parser.feed(html)
        parser.close()

        self.assertEqual(
            "".join(parser.parts),
            item.text,
        )

        self.assertEqual(clean(html), html)

    def test_plain_item(self):

        self.assert_item(
            self.make_item(
                "1.",
                [("Normal text", False, False)],
                1,
            ),
            "Normal text",
        )

    def test_bold_item(self):

        self.assert_item(
            self.make_item(
                "1.",
                [
                    ("Check", True, False),
                    ("settings", True, False),
                ],
                1,
            ),
            "<strong>Check settings</strong>",
        )

    def test_italic_item(self):

        self.assert_item(
            self.make_item(
                "•",
                [("Important note", False, True)],
            ),
            "<em>Important note</em>",
        )

    def test_combined_item(self):

        self.assert_item(
            self.make_item(
                "◆",
                [("Important warning", True, True)],
            ),
            "<em><strong>Important warning"
            "</strong></em>",
        )

    def test_partial_formatting(self):

        self.assert_item(
            self.make_item(
                "a.",
                [
                    ("Check", False, False),
                    ("settings", True, False),
                    ("carefully", False, True),
                ],
                1,
            ),
            "Check <strong>settings</strong> "
            "<em>carefully</em>",
        )

    def test_marker_format_not_inherited(self):

        self.assert_item(
            self.make_item(
                "1.",
                [("Normal text", False, False)],
                1,
                marker_bold=True,
                marker_italic=True,
            ),
            "Normal text",
        )

    def test_shared_marker_format(self):

        self.assert_item(
            self.make_item(
                "1.",
                [("Bold text", True, False)],
                1,
                marker_bold=True,
            ),
            "<strong>Bold text</strong>",
        )

    def test_russian_text(self):

        self.assert_item(
            self.make_item(
                "а)",
                [
                    ("Проверить", False, False),
                    ("настройки системы", True, False),
                ],
                1,
            ),
            "Проверить <strong>настройки системы"
            "</strong>",
        )

    def test_multiline_item(self):

        source = self.make_block([
            [
                ("1.", False, False),
                ("Check", True, False),
            ],
            [
                ("system settings", True, False),
                ("now.", False, False),
            ],
        ])

        item = ListItem(
            marker="1.",
            text="Check system settings now.",
            source=source,
            ordinal=1,
        )

        self.assert_item(
            item,
            "<strong>Check system settings</strong> now.",
        )

    def test_html_escaping(self):

        self.assert_item(
            self.make_item(
                "•",
                [
                    ("<script>", True, False),
                    ("A&B", True, False),
                ],
            ),
            "<strong>&lt;script&gt; A&amp;B</strong>",
        )

    def test_mismatched_text_fallback(self):

        item = self.make_item(
            "1.",
            [("Different", True, False)],
            1,
        )

        item.text = "Original & safe"

        self.assert_item(
            item,
            "Original &amp; safe",
        )

    def test_mismatched_marker_fallback(self):

        item = self.make_item(
            "1.",
            [("Important", True, False)],
            1,
        )

        item.marker = "2."

        self.assert_item(item, "Important")

    def test_no_source_lines(self):

        item = self.make_item(
            "1.",
            [("Important", True, False)],
            1,
        )

        item.source.lines.clear()

        self.assert_item(item, "Important")

    def test_native_ordered_list(self):

        items = [
            self.make_item(
                "3.",
                [("First", True, False)],
                3,
            ),
            self.make_item(
                "5.",
                [("Second", False, True)],
                5,
            ),
        ]

        block = ListBlock(
            page_number=1,
            list_type="ordered",
            items=items,
            start=3,
            marker_style=".",
        )

        html = render_list(block)

        self.assertIn('<ol start="3">', html)

        self.assertIn(
            "<li><strong>First</strong></li>",
            html,
        )

        self.assertIn(
            '<li value="5"><em>Second</em></li>',
            html,
        )

        self.assertEqual(clean(html), html)

    def test_native_bullet_list(self):

        block = ListBlock(
            page_number=1,
            list_type="unordered",
            items=[
                self.make_item(
                    "•",
                    [("First", True, False)],
                ),
                self.make_item(
                    "•",
                    [("Second", False, True)],
                ),
            ],
            marker_style="•",
        )

        html = render_list(block)

        self.assertIn("<ul>", html)

        self.assertIn(
            "<li><strong>First</strong></li>",
            html,
        )

        self.assertIn(
            "<li><em>Second</em></li>",
            html,
        )

        self.assertEqual(clean(html), html)

    def test_custom_marker_list(self):

        block = ListBlock(
            page_number=1,
            list_type="unordered",
            items=[
                self.make_item(
                    "◆",
                    [("First", True, False)],
                ),
                self.make_item(
                    "◇",
                    [("Second", False, True)],
                ),
            ],
            marker_style="mixed-bullets",
        )

        html = render_list(block)

        self.assertIn(
            '<ul class="original-markers">',
            html,
        )

        self.assertIn(
            '<span class="list-marker">◆</span> '
            '<strong>First</strong>',
            html,
        )

        self.assertIn(
            '<span class="list-marker">◇</span> '
            '<em>Second</em>',
            html,
        )

        self.assertEqual(clean(html), html)

    def test_nested_three_levels(self):

        rows = [
            (40, "1.", "Parent", True, False),
            (60, "•", "Child", False, True),
            (80, "a.", "Grandchild", True, True),
            (80, "b.", "Next grandchild", True, False),
            (60, "•", "Next child", False, False),
            (40, "2.", "Next parent", False, False),
        ]

        blocks = [
            self.make_block(
                [[
                    (marker, False, False),
                    (text, bold, italic),
                ]],
                left=left,
                top=100 + index * 14,
            )
            for index, (
                left, marker, text, bold, italic
            ) in enumerate(rows)
        ]

        result = reconstruct_lists(blocks)

        nested = [
            block
            for block in result
            if isinstance(block, ListBlock)
            and block.nested_items
        ]

        self.assertEqual(len(nested), 1)

        html = render_list(nested[0])

        self.assertIn(
            "<strong>Parent</strong>",
            html,
        )

        self.assertIn(
            "<em>Child</em>",
            html,
        )

        self.assertIn(
            "<em><strong>Grandchild</strong></em>",
            html,
        )

        self.assertIn(
            "<strong>Next grandchild</strong>",
            html,
        )

        self.assertEqual(clean(html), html)
        self.assertEqual(clean(clean(html)), html)

    def test_no_source_mutation(self):

        item = self.make_item(
            "1.",
            [("Important", True, True)],
            1,
        )

        before = repr(item)

        render_list_item_text(item)

        self.assertEqual(repr(item), before)


if __name__ == "__main__":
    unittest.main()
