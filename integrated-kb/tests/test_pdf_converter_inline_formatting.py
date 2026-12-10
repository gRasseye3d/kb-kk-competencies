"""Regression tests for semantic inline formatting."""

import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    TextSpan,
    TextLine,
)

from app.pdf_converter.inline_formatting import (
    InlineRun,
    append_run,
    build_line_runs,
    render_runs,
)

from app.pdf_converter.html_builder import render_line


class TextInspector(HTMLParser):

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


class InlineFormattingTests(unittest.TestCase):

    def make_line(self, words, text=None):

        spans = []
        x = 40.0

        for word, bold, italic in words:

            width = max(len(word), 1) * 5

            spans.append(
                TextSpan(
                    text=word,
                    bbox=BoundingBox(
                        x, 100, x + width, 110
                    ),
                    font_name="TestFont",
                    font_size=10,
                    bold=bold,
                    italic=italic,
                )
            )

            x += width + 3

        return TextLine(
            page_number=1,
            text=(
                text if text is not None
                else " ".join(
                    word for word, _, _ in words
                )
            ),
            bbox=BoundingBox(40, 100, x, 110),
            spans=spans,
            font_size=10,
        )

    def assert_html(self, words, expected):

        line = self.make_line(words)

        html = render_line(line)

        self.assertEqual(html, expected)

        parser = TextInspector()
        parser.feed(html)
        parser.close()

        self.assertEqual(
            "".join(parser.parts),
            line.text,
        )

        self.assertEqual(clean(html), html)

    def test_plain_text(self):

        self.assert_html(
            [
                ("Normal", False, False),
                ("text", False, False),
            ],
            "Normal text",
        )

    def test_merge_bold(self):

        self.assert_html(
            [
                ("Check", True, False),
                ("system", True, False),
                ("settings", True, False),
            ],
            "<strong>Check system settings</strong>",
        )

    def test_merge_italic(self):

        self.assert_html(
            [
                ("Important", False, True),
                ("note", False, True),
            ],
            "<em>Important note</em>",
        )

    def test_merge_combined(self):

        self.assert_html(
            [
                ("Important", True, True),
                ("warning", True, True),
            ],
            "<em><strong>Important warning</strong></em>",
        )

    def test_mixed_styles(self):

        self.assert_html(
            [
                ("Check", False, False),
                ("settings", True, False),
                ("carefully", False, True),
            ],
            "Check <strong>settings</strong> "
            "<em>carefully</em>",
        )

    def test_shared_bold_space(self):

        self.assert_html(
            [
                ("First", True, False),
                ("second", True, True),
            ],
            "<strong>First </strong>"
            "<em><strong>second</strong></em>",
        )

    def test_shared_italic_space(self):

        self.assert_html(
            [
                ("First", False, True),
                ("second", True, True),
            ],
            "<em>First </em>"
            "<em><strong>second</strong></em>",
        )

    def test_russian_text(self):

        self.assert_html(
            [
                ("Проверка", True, False),
                ("настроек", True, False),
                ("системы", True, False),
            ],
            "<strong>Проверка настроек системы</strong>",
        )

    def test_html_escaping(self):

        self.assert_html(
            [
                ("<script>", True, False),
                ("A&B", True, False),
            ],
            "<strong>&lt;script&gt; A&amp;B</strong>",
        )

    def test_punctuation(self):

        self.assert_html(
            [
                ("Warning!", True, False),
                ("Check.", False, False),
            ],
            "<strong>Warning!</strong> Check.",
        )

    def test_adjacent_fragments(self):

        line = self.make_line([
            ("Set", True, False),
            ("tings", True, False),
        ], text="Settings")

        line.spans[1].bbox.x0 = (
            line.spans[0].bbox.x1
        )

        self.assertEqual(
            render_line(line),
            "<strong>Settings</strong>",
        )

    def test_text_mismatch_fallback(self):

        line = self.make_line(
            [("Different", True, False)],
            text="Original & safe",
        )

        self.assertEqual(
            render_line(line),
            "Original &amp; safe",
        )

    def test_no_spans_fallback(self):

        line = self.make_line(
            [],
            text="<Original>",
        )

        self.assertEqual(
            render_line(line),
            "&lt;Original&gt;",
        )

    def test_empty_line(self):

        self.assertEqual(
            render_line(self.make_line([])),
            "",
        )

    def test_no_source_mutation(self):

        line = self.make_line([
            ("First", True, False),
            ("second", True, False),
        ])

        before = repr(line)

        build_line_runs(line)

        self.assertEqual(repr(line), before)

    def test_deterministic_rendering(self):

        line = self.make_line([
            ("First", True, True),
            ("second", False, False),
        ])

        self.assertEqual(
            render_line(line),
            render_line(line),
        )

    def test_run_merging(self):

        runs = []

        append_run(runs, "A", True, False)
        append_run(runs, " ", True, False)
        append_run(runs, "B", True, False)

        self.assertEqual(
            runs,
            [InlineRun("A B", True, False)],
        )

    def test_empty_run(self):

        runs = []

        append_run(runs, "")

        self.assertEqual(runs, [])
        self.assertEqual(render_runs(runs), "")


if __name__ == "__main__":
    unittest.main()
