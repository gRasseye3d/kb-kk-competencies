"""Tests for hyperlinks in formatted PDF article text."""

import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    TextSpan,
    TextLine,
    StructuredLine,
    ContentBlock,
    ListItem,
)

from app.pdf_converter.inline_formatting import (
    InlineRun,
    append_run,
    render_runs,
    build_line_runs,
    build_block_runs,
    slice_runs,
    render_list_item_text,
)


URL = "https://example.com/docs"
OTHER = "https://example.org/help"


class Inspector(HTMLParser):

    def __init__(self):
        super().__init__()
        self.text = []
        self.links = []

    def handle_data(self, data):
        self.text.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs)["href"])


class LinkFormattingTests(unittest.TestCase):

    def assert_html(self, runs, expected):

        html = render_runs(runs)

        self.assertEqual(html, expected)
        self.assertEqual(clean(html), html)
        self.assertEqual(clean(clean(html)), html)

        parser = Inspector()
        parser.feed(html)
        parser.close()

        self.assertEqual(
            "".join(parser.text),
            "".join(run.text for run in runs),
        )

    def make_line(self, words, top=100):

        spans = []
        x = 40.0

        for text, bold, italic, href in words:

            width = max(len(text), 1) * 5

            spans.append(
                TextSpan(
                    text=text,
                    bbox=BoundingBox(
                        x, top,
                        x + width, top + 10,
                    ),
                    font_name="Helvetica",
                    font_size=10,
                    bold=bold,
                    italic=italic,
                    href=href,
                )
            )

            x += width + 3

        return TextLine(
            page_number=1,
            text=" ".join(
                word[0] for word in words
            ),
            bbox=BoundingBox(
                40, top, x, top + 10
            ),
            spans=spans,
            font_size=10,
        )

    def make_block(self, rows):

        lines = [
            StructuredLine(
                line=self.make_line(
                    words,
                    top=100 + index * 14,
                )
            )
            for index, words in enumerate(rows)
        ]

        return ContentBlock(
            page_number=1,
            kind="paragraph",
            text=" ".join(
                item.line.text for item in lines
            ),
            bbox=BoundingBox(40, 100, 500, 150),
            lines=lines,
            font_size=10,
        )

    def test_plain_link(self):

        self.assert_html(
            [InlineRun("Documentation", href=URL)],
            f'<a href="{URL}">Documentation</a>',
        )

    def test_bold_link(self):

        self.assert_html(
            [InlineRun("Important", True, False, URL)],
            f'<a href="{URL}">'
            '<strong>Important</strong></a>',
        )

    def test_italic_link(self):

        self.assert_html(
            [InlineRun("Important", False, True, URL)],
            f'<a href="{URL}">'
            '<em>Important</em></a>',
        )

    def test_combined_link(self):

        self.assert_html(
            [InlineRun("Important", True, True, URL)],
            f'<a href="{URL}">'
            '<em><strong>Important</strong></em></a>',
        )

    def test_same_link_different_styles(self):

        self.assert_html(
            [
                InlineRun("Read ", href=URL),
                InlineRun("documentation", True, False, URL),
            ],
            f'<a href="{URL}">Read '
            '<strong>documentation</strong></a>',
        )

    def test_different_links(self):

        self.assert_html(
            [
                InlineRun("First", href=URL),
                InlineRun(" "),
                InlineRun("Second", href=OTHER),
            ],
            f'<a href="{URL}">First</a> '
            f'<a href="{OTHER}">Second</a>',
        )

    def test_plain_text_boundaries(self):

        self.assert_html(
            [
                InlineRun("Read "),
                InlineRun("documentation", href=URL),
                InlineRun(" carefully."),
            ],
            f'Read <a href="{URL}">'
            'documentation</a> carefully.',
        )

    def test_unsafe_link(self):

        self.assert_html(
            [
                InlineRun(
                    "Important",
                    True,
                    False,
                    "javascript:alert(1)",
                )
            ],
            "<strong>Important</strong>",
        )

    def test_escaped_uri(self):

        self.assert_html(
            [
                InlineRun(
                    "A&B",
                    href=URL + "?x=1&y=2",
                )
            ],
            f'<a href="{URL}?x=1&amp;y=2">'
            'A&amp;B</a>',
        )

    def test_escaped_text(self):

        self.assert_html(
            [InlineRun("<script>", href=URL)],
            f'<a href="{URL}">'
            '&lt;script&gt;</a>',
        )

    def test_mailto(self):

        self.assert_html(
            [
                InlineRun(
                    "Support",
                    href="mailto:user@example.com",
                )
            ],
            '<a href="mailto:user@example.com">'
            'Support</a>',
        )

    def test_merge_same_href(self):

        runs = []

        append_run(runs, "Read", href=URL)
        append_run(runs, " docs", href=URL)

        self.assertEqual(
            runs,
            [InlineRun("Read docs", href=URL)],
        )

    def test_no_merge_different_href(self):

        runs = []

        append_run(runs, "First", href=URL)
        append_run(runs, "Second", href=OTHER)

        self.assertEqual(len(runs), 2)

    def test_multispan_link(self):

        line = self.make_line([
            ("Read", False, False, URL),
            ("documentation", False, False, URL),
        ])

        self.assertEqual(
            build_line_runs(line),
            [InlineRun("Read documentation", href=URL)],
        )

    def test_unlinked_space(self):

        line = self.make_line([
            ("First", False, False, URL),
            ("Second", False, False, OTHER),
        ])

        self.assertEqual(
            build_line_runs(line),
            [
                InlineRun("First", href=URL),
                InlineRun(" "),
                InlineRun("Second", href=OTHER),
            ],
        )

    def test_multiline_link(self):

        block = self.make_block([
            [("Read", False, False, URL)],
            [("documentation", True, False, URL)],
        ])

        self.assert_html(
            build_block_runs(block),
            f'<a href="{URL}">Read '
            '<strong>documentation</strong></a>',
        )

    def test_slice_preserves_link(self):

        self.assertEqual(
            slice_runs(
                [InlineRun("Documentation", href=URL)],
                0,
                3,
            ),
            [InlineRun("Doc", href=URL)],
        )

    def test_list_item_link(self):

        block = self.make_block([
            [
                ("1.", False, False, None),
                ("Read", False, False, None),
                ("documentation", True, False, URL),
            ]
        ])

        item = ListItem(
            marker="1.",
            text="Read documentation",
            source=block,
            ordinal=1,
        )

        self.assertEqual(
            render_list_item_text(item),
            f'Read <a href="{URL}">'
            '<strong>documentation</strong></a>',
        )

    def test_mismatch_fallback(self):

        line = self.make_line([
            ("Different", True, False, URL),
        ])

        line.text = "Original & safe"

        self.assertEqual(
            render_runs(build_line_runs(line)),
            "Original &amp; safe",
        )

    def test_no_source_mutation(self):

        block = self.make_block([
            [("Documentation", True, True, URL)],
        ])

        before = repr(block)

        render_runs(build_block_runs(block))

        self.assertEqual(repr(block), before)


if __name__ == "__main__":
    unittest.main()
