"""Regression tests for special numeric list markers."""

import unittest

from html import escape

from app.pdf_converter.models import (
    BoundingBox,
    ContentBlock,
    ListBlock,
    StructuredLine,
    TextLine,
)

from app.pdf_converter.paragraphs import (
    reconstruct_blocks,
)

from app.pdf_converter.lists import (
    reconstruct_lists,
)

from app.pdf_converter.html_builder import (
    render_list,
)

from app.pdf_converter.hierarchical_numbering import (
    parse_hierarchical_marker,
    detect_hierarchical_sequences,
    compatible_hierarchical_geometry,
)


class SpecialNumberingTests(unittest.TestCase):

    def make_lines(
        self,
        texts,
        *,
        pages=None,
        positions=None,
        fonts=None,
        spacing=14,
    ):

        result = []

        for index, text in enumerate(texts):

            page = pages[index] if pages else 1
            left = positions[index] if positions else 40
            size = fonts[index] if fonts else 10

            top = 100 + index * spacing

            result.append(
                StructuredLine(
                    line=TextLine(
                        page_number=page,
                        text=text,
                        bbox=BoundingBox(
                            left,
                            top,
                            left + 200,
                            top + size,
                        ),
                        font_size=size,
                    ),
                    kind="paragraph",
                )
            )

        return result

    def convert(self, texts, **options):

        lines = self.make_lines(
            texts,
            **options,
        )

        blocks = reconstruct_blocks(lines)

        result = reconstruct_lists(blocks)

        recovered = []

        for block in result:

            if isinstance(block, ListBlock):

                recovered.extend(
                    item.source
                    for item in block.items
                )

            else:

                recovered.append(block)

        self.assertEqual(
            len(recovered),
            len(blocks),
        )

        for original, restored in zip(
            blocks,
            recovered,
        ):
            self.assertIs(original, restored)

        recovered_lines = [
            line
            for block in recovered
            for line in block.lines
        ]

        self.assertEqual(
            len(recovered_lines),
            len(lines),
        )

        for original, restored in zip(
            lines,
            recovered_lines,
        ):
            self.assertIs(original, restored)

        return result

    def assert_markers(
        self,
        markers,
        *,
        style=None,
    ):

        texts = [
            marker + " Test item"
            for marker in markers
        ]

        result = self.convert(texts)

        self.assertEqual(len(result), 1)

        block = result[0]

        self.assertIsInstance(block, ListBlock)

        self.assertEqual(
            [item.marker for item in block.items],
            markers,
        )

        self.assertEqual(
            [item.text for item in block.items],
            ["Test item"] * len(markers),
        )

        if style is not None:

            self.assertEqual(
                block.marker_style,
                style,
            )

        html = render_list(block)

        if "original-markers" in html:

            for marker in markers:

                self.assertIn(
                    f">{escape(marker)}</span>",
                    html,
                )

        return block

    def assert_no_list(self, texts, **options):

        result = self.convert(
            texts,
            **options,
        )

        self.assertFalse(
            any(
                isinstance(block, ListBlock)
                for block in result
            )
        )

    def test_round_brackets(self):
        self.assert_markers(
            ["(1)", "(2)", "(3)"]
        )

    def test_square_brackets(self):
        self.assert_markers(
            ["[1]", "[2]", "[3]"]
        )

    def test_padded_round_brackets(self):
        self.assert_markers(
            ["(01)", "(02)", "(03)"]
        )

    def test_padded_square_brackets(self):
        self.assert_markers(
            ["[01]", "[02]", "[03]"]
        )

    def test_bracketed_gaps(self):
        self.assert_markers(
            ["(1)", "(3)", "(5)"]
        )

    def test_bracketed_zero_start(self):
        block = self.assert_markers(
            ["(0)", "(1)", "(2)"]
        )
        self.assertEqual(block.start, 0)

    def test_bracketed_custom_start(self):
        block = self.assert_markers(
            ["[5]", "[6]", "[7]"]
        )
        self.assertEqual(block.start, 5)

    def test_bracketed_mixed_styles(self):
        self.assert_no_list([
            "(1) Test item",
            "[2] Test item",
            "(3) Test item",
        ])

    def test_circled_numbers(self):
        self.assert_markers(
            ["①", "②", "③"]
        )

    def test_negative_circled_numbers(self):
        self.assert_markers(
            ["❶", "❷", "❸"]
        )

    def test_parenthesized_unicode(self):
        self.assert_markers(
            ["⑴", "⑵", "⑶"]
        )

    def test_full_stop_unicode(self):
        self.assert_markers(
            ["⒈", "⒉", "⒊"]
        )

    def test_double_circled_numbers(self):
        self.assert_markers(
            ["⓵", "⓶", "⓷"]
        )

    def test_unicode_zero_start(self):
        block = self.assert_markers(
            ["⓪", "①", "②"]
        )
        self.assertEqual(block.start, 0)

    def test_unicode_ten_transition(self):
        self.assert_markers(
            ["⑨", "⑩", "⑪"]
        )

    def test_unicode_upper_limit(self):
        self.assert_markers(
            ["⑱", "⑲", "⑳"]
        )

    def test_unicode_gaps(self):
        self.assert_markers(
            ["①", "③", "⑤"]
        )

    def test_unicode_mixed_families(self):
        self.assert_no_list([
            "① Test item",
            "❷ Test item",
            "⑶ Test item",
        ])

    def test_unicode_repeated_markers(self):
        self.assert_no_list([
            "① Test item",
            "① Test item",
            "① Test item",
        ])

    def test_unicode_unsupported_symbols(self):

        for marker in ("²", "₁", "½", "Ⅲ", "㊀"):

            with self.subTest(marker=marker):

                self.assert_no_list([
                    marker + " First item",
                    marker + " Second item",
                ])

    def test_hierarchical_two_levels(self):

        block = self.assert_markers(
            ["1.1", "1.2", "1.3"],
            style="hierarchical-no-dot",
        )

        self.assertEqual(
            [item.depth for item in block.items],
            [2, 2, 2],
        )

    def test_hierarchical_three_levels(self):

        block = self.assert_markers(
            ["2.1.1", "2.1.2", "2.1.3"],
            style="hierarchical-no-dot",
        )

        self.assertEqual(
            [item.depth for item in block.items],
            [3, 3, 3],
        )

    def test_hierarchical_leading_zeroes(self):
        self.assert_markers(
            ["01.01", "01.02", "01.03"],
            style="hierarchical-no-dot",
        )

    def test_hierarchical_gaps(self):

        block = self.assert_markers(
            ["1.1", "1.3", "1.5"],
            style="hierarchical-no-dot",
        )

        self.assertEqual(
            [item.ordinal for item in block.items],
            [1, 3, 5],
        )

    def test_hierarchical_custom_start(self):

        block = self.assert_markers(
            ["2.5", "2.6", "2.7"],
            style="hierarchical-no-dot",
        )

        self.assertEqual(block.start, 5)

    def test_hierarchical_two_items(self):
        self.assert_markers(
            ["1.1", "1.2"],
            style="hierarchical-no-dot",
        )

    def test_hierarchical_single_item(self):
        self.assert_no_list([
            "1.1 Open settings",
        ])

    def test_hierarchical_insufficient_evidence(self):
        self.assert_no_list([
            "1.1 Open settings",
            "1.3 Save changes",
        ])

    def test_hierarchical_independent_prefixes(self):

        result = self.convert([
            "1.1 Open settings",
            "1.2 Select account",
            "2.1 Open profile",
            "2.2 Save profile",
        ])

        self.assertEqual(len(result), 2)

        self.assertTrue(
            all(
                isinstance(block, ListBlock)
                for block in result
            )
        )

        self.assertEqual(
            [
                [item.marker for item in block.items]
                for block in result
            ],
            [
                ["1.1", "1.2"],
                ["2.1", "2.2"],
            ],
        )

    def test_hierarchical_repeated_numbers(self):
        self.assert_no_list([
            "1.1 First item",
            "1.1 Second item",
            "1.1 Third item",
        ])

    def test_hierarchical_decreasing_numbers(self):
        self.assert_no_list([
            "1.3 First item",
            "1.2 Second item",
            "1.1 Third item",
        ])

    def test_hierarchical_different_pages(self):
        self.assert_no_list(
            [
                "1.1 First item",
                "1.2 Second item",
                "1.3 Third item",
            ],
            pages=[1, 2, 3],
        )

    def test_hierarchical_different_indentation(self):
        self.assert_no_list(
            [
                "1.1 First item",
                "1.2 Second item",
                "1.3 Third item",
            ],
            positions=[40, 80, 120],
        )

    def test_hierarchical_different_fonts(self):
        self.assert_no_list(
            [
                "1.1 First item",
                "1.2 Second item",
                "1.3 Third item",
            ],
            fonts=[10, 15, 20],
        )

    def test_hierarchical_large_vertical_gap(self):
        self.assert_no_list(
            [
                "1.1 First item",
                "1.2 Second item",
                "1.3 Third item",
            ],
            spacing=100,
        )

    def test_decimal_values(self):
        self.assert_no_list([
            "1.25 Test value",
            "2.50 Test value",
            "3.75 Test value",
        ])

    def test_measurements(self):
        self.assert_no_list([
            "1.1 kg of material",
            "1.2 kg of material",
            "1.3 kg of material",
        ])

    def test_dates(self):
        self.assert_no_list([
            "01.12.2026 First event",
            "02.12.2026 Second event",
            "03.12.2026 Third event",
        ])

    def test_software_versions(self):
        self.assert_no_list([
            "1.2.1 Initial release",
            "1.2.2 Bug fixes",
            "1.2.3 New features",
        ])

    def test_zero_component_versions(self):
        self.assert_no_list([
            "1.0.0 Initial release",
            "1.0.1 Bug fixes",
            "1.0.2 New features",
        ])

    def test_ip_addresses(self):
        self.assert_no_list([
            "192.0.2.1 Gateway server",
            "192.0.2.2 Internal server",
            "192.0.2.3 Client device",
        ])

    def test_invalid_hierarchical_markers(self):

        for text in (
            "1.1",
            "1.1 Settings",
            "1.1Open settings",
            "1..2 Open settings",
            "0.1 Open settings",
            "1.0 Open settings",
            "1234567.1 Open settings",
            "1.2.3.4 Open settings",
        ):

            with self.subTest(text=text):

                self.assertIsNone(
                    parse_hierarchical_marker(text)
                )

    def test_existing_numbering(self):

        scenarios = (
            ["1.", "2.", "3."],
            ["1)", "2)", "3)"],
            ["01.", "02.", "03."],
            ["1.1.", "1.2.", "1.3."],
            ["a.", "b.", "c."],
            ["I.", "II.", "III."],
            ["а.", "б.", "в."],
            ["•", "•", "•"],
        )

        for markers in scenarios:

            with self.subTest(markers=markers):

                self.assert_markers(markers)

    def test_unsafe_html_escaped(self):

        for markers in (
            ["(1)", "(2)"],
            ["①", "②"],
            ["1.1", "1.2"],
        ):

            with self.subTest(markers=markers):

                result = self.convert([
                    markers[0]
                    + " Open <script>alert(1)</script>",
                    markers[1]
                    + " Save changes",
                ])

                self.assertEqual(len(result), 1)

                self.assertIsInstance(
                    result[0],
                    ListBlock,
                )

                html = render_list(result[0])

                self.assertNotIn("<script>", html)

                self.assertIn(
                    "&lt;script&gt;",
                    html,
                )

    def test_deterministic_html(self):

        texts = [
            "1.1 Open settings",
            "1.2 Select account",
            "1.3 Save changes",
        ]

        first = self.convert(texts)
        second = self.convert(texts)

        self.assertEqual(
            render_list(first[0]),
            render_list(second[0]),
        )

    def test_empty_sequence(self):

        self.assertEqual(
            detect_hierarchical_sequences([]),
            [],
        )

    def test_invalid_geometry(self):

        lines = self.make_lines([
            "1.1 First item",
            "1.2 Second item",
        ])

        blocks = [
            ContentBlock(
                page_number=item.line.page_number,
                kind=item.kind,
                text=item.line.text,
                bbox=item.line.bbox,
                font_size=item.line.font_size,
                lines=[item],
            )
            for item in lines
        ]

        self.assertTrue(
            compatible_hierarchical_geometry(
                blocks[0],
                blocks[1],
            )
        )

        blocks[1].bbox.x0 = float("nan")

        self.assertFalse(
            compatible_hierarchical_geometry(
                blocks[0],
                blocks[1],
            )
        )


if __name__ == "__main__":
    unittest.main()
