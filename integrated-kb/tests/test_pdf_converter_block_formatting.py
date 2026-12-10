"""Regression tests for multiline inline formatting."""

import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    ContentBlock,
    StructuredLine,
    TextLine,
    TextSpan,
)

from app.pdf_converter.inline_formatting import (
    InlineRun,
    build_block_runs,
    slice_runs,
)

from app.pdf_converter.html_builder import (
    render_content_block,
)


class TextInspector(HTMLParser):

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


class BlockFormattingTests(unittest.TestCase):

    def make_block(
        self,
        rows,
        text=None,
        heading_level=0,
    ):

        lines = []

        for index, row in enumerate(rows):

            top = 100 + index * 14
            x = 40.0
            spans = []

            for word, bold, italic in row:

                width = max(len(word), 1) * 5

                spans.append(
                    TextSpan(
                        text=word,
                        bbox=BoundingBox(
                            x, top,
                            x + width, top + 10,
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
                    40, top, x, top + 10
                ),
                spans=spans,
                font_size=10,
            )

            lines.append(
                StructuredLine(
                    line=line,
                    kind=(
                        "heading"
                        if heading_level
                        else "paragraph"
                    ),
                    heading_level=heading_level,
                )
            )

        return ContentBlock(
            page_number=1,
            kind=(
                "heading"
                if heading_level
                else "paragraph"
            ),
            text=(
                text if text is not None
                else " ".join(
                    item.line.text.strip()
                    for item in lines
                    if item.line.text.strip()
                )
            ),
            bbox=BoundingBox(
                40, 100, 500,
                110 + len(lines) * 14,
            ),
            lines=lines,
            heading_level=heading_level,
            font_size=10,
        )

    def assert_render(
        self,
        rows,
        expected,
        **kwargs,
    ):

        block = self.make_block(
            rows,
            **kwargs,
        )

        html = render_content_block(block)

        self.assertEqual(html, expected)

        parser = TextInspector()
        parser.feed(html)
        parser.close()

        self.assertEqual(
            "".join(parser.parts),
            block.text,
        )

        self.assertEqual(clean(html), html)

    def test_multiline_plain(self):

        self.assert_render(
            [
                [("First line", False, False)],
                [("Second line", False, False)],
            ],
            "<p>First line Second line</p>",
        )

    def test_multiline_bold(self):

        self.assert_render(
            [
                [("Check", True, False)],
                [("system settings", True, False)],
            ],
            "<p><strong>Check system settings"
            "</strong></p>",
        )

    def test_multiline_italic(self):

        self.assert_render(
            [
                [("Important", False, True)],
                [("information", False, True)],
            ],
            "<p><em>Important information</em></p>",
        )

    def test_multiline_combined(self):

        self.assert_render(
            [
                [("Important", True, True)],
                [("warning", True, True)],
            ],
            "<p><em><strong>Important warning"
            "</strong></em></p>",
        )

    def test_partial_formatting(self):

        self.assert_render(
            [
                [
                    ("Please", False, False),
                    ("check", True, False),
                ],
                [
                    ("settings", True, False),
                    ("now.", False, False),
                ],
            ],
            "<p>Please <strong>check settings"
            "</strong> now.</p>",
        )

    def test_style_transition(self):

        self.assert_render(
            [
                [("Bold", True, False)],
                [("Italic", False, True)],
            ],
            "<p><strong>Bold</strong> "
            "<em>Italic</em></p>",
        )

    def test_three_lines(self):

        self.assert_render(
            [
                [("First", True, False)],
                [("second", True, False)],
                [("third", True, False)],
            ],
            "<p><strong>First second third"
            "</strong></p>",
        )

    def test_russian_text(self):

        self.assert_render(
            [
                [
                    ("Проверьте", False, False),
                    ("настройки", True, False),
                ],
                [
                    ("подключения", True, False),
                    ("к серверу.", False, False),
                ],
            ],
            "<p>Проверьте <strong>настройки "
            "подключения</strong> к серверу.</p>",
        )

    def test_multiline_heading(self):

        self.assert_render(
            [
                [("System", True, False)],
                [("configuration", True, False)],
            ],
            "<h2><strong>System configuration"
            "</strong></h2>",
            heading_level=2,
        )

    def test_heading_levels(self):

        for level in (1, 2, 3):

            with self.subTest(level=level):

                self.assert_render(
                    [
                        [("Heading", False, True)],
                        [("text", False, True)],
                    ],
                    f"<h{level}><em>Heading text"
                    f"</em></h{level}>",
                    heading_level=level,
                )

    def test_whitespace_trimming(self):

        self.assert_render(
            [
                [("  First  ", True, False)],
                [("  second  ", True, False)],
            ],
            "<p><strong>First second</strong></p>",
        )

    def test_empty_line(self):

        self.assert_render(
            [
                [("First", True, False)],
                [],
                [("second", True, False)],
            ],
            "<p><strong>First second</strong></p>",
        )

    def test_html_escaping(self):

        self.assert_render(
            [
                [("<script>", True, False)],
                [("A&B", True, False)],
            ],
            "<p><strong>&lt;script&gt; A&amp;B"
            "</strong></p>",
        )

    def test_text_mismatch_fallback(self):

        self.assert_render(
            [
                [("Different", True, False)],
                [("text", True, False)],
            ],
            "<p>Original &amp; safe</p>",
            text="Original & safe",
        )

    def test_no_lines_fallback(self):

        self.assert_render(
            [],
            "<p>Original text</p>",
            text="Original text",
        )

    def test_no_source_mutation(self):

        block = self.make_block([
            [("First", True, False)],
            [("second", True, False)],
        ])

        before = repr(block)

        build_block_runs(block)

        self.assertEqual(repr(block), before)

    def test_deterministic_rendering(self):

        block = self.make_block([
            [("First", True, True)],
            [("second", True, True)],
        ])

        self.assertEqual(
            render_content_block(block),
            render_content_block(block),
        )

    def test_slice_preserves_styles(self):

        runs = [
            InlineRun("123 ", True, False),
            InlineRun("Important", True, True),
            InlineRun(" text"),
        ]

        self.assertEqual(
            slice_runs(runs, 4, 18),
            [
                InlineRun("Important", True, True),
                InlineRun(" text"),
            ],
        )

    def test_slice_inside_word(self):

        self.assertEqual(
            slice_runs(
                [InlineRun("Settings", True, False)],
                0,
                3,
            ),
            [InlineRun("Set", True, False)],
        )

    def test_invalid_slice(self):

        for start, end in [
            (-1, 2),
            (2, 1),
            (0, 10),
        ]:

            with self.subTest(start=start, end=end):

                with self.assertRaises(ValueError):

                    slice_runs(
                        [InlineRun("ABC")],
                        start,
                        end,
                    )


if __name__ == "__main__":
    unittest.main()
