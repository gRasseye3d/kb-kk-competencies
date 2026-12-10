"""Regression tests for numeric, alphabetic and Roman lists."""

import unittest

from html import escape

from app.pdf_converter.models import (
    BoundingBox,
    ListBlock,
    StructuredLine,
    TextLine,
)

from app.pdf_converter.paragraphs import (
    reconstruct_blocks,
    roman_ordinal,
)

from app.pdf_converter.lists import (
    reconstruct_lists,
)

from app.pdf_converter.html_builder import (
    render_list,
    roman_marker,
)


class NumberedListTests(unittest.TestCase):

    def convert(
        self,
        markers,
        *,
        pages=None,
        positions=None,
        fonts=None,
        spacing=14,
    ):

        lines = []

        for index, marker in enumerate(markers):

            page = pages[index] if pages else 1
            left = positions[index] if positions else 40
            size = fonts[index] if fonts else 10
            top = 100 + index * spacing

            lines.append(
                StructuredLine(
                    line=TextLine(
                        page_number=page,
                        text=marker + " Test item",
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

    def assert_list(
        self,
        markers,
        ordinals,
        *,
        depth=1,
        expected_type="ordered",
        **options,
    ):

        result = self.convert(
            markers,
            **options,
        )

        self.assertEqual(len(result), 1)

        block = result[0]

        self.assertIsInstance(
            block,
            ListBlock,
        )

        self.assertEqual(
            block.list_type,
            expected_type,
        )

        self.assertEqual(
            block.start,
            ordinals[0],
        )

        self.assertEqual(
            [item.marker for item in block.items],
            markers,
        )

        self.assertEqual(
            [item.ordinal for item in block.items],
            ordinals,
        )

        self.assertEqual(
            [item.depth for item in block.items],
            [depth] * len(markers),
        )

        self.assertEqual(
            [item.text for item in block.items],
            ["Test item"] * len(markers),
        )

        return block

    def assert_no_list(
        self,
        markers,
        **options,
    ):

        result = self.convert(
            markers,
            **options,
        )

        self.assertFalse(
            any(
                isinstance(block, ListBlock)
                for block in result
            )
        )

    def assert_original_markers(self, block):

        html = render_list(block)

        self.assertIn(
            "original-markers",
            html,
        )

        for item in block.items:

            self.assertIn(
                f">{escape(item.marker)}</span>",
                html,
            )

    # Ordinary numeric numbering

    def test_numeric_sequence(self):

        block = self.assert_list(
            ["1.", "2.", "3."],
            [1, 2, 3],
        )

        self.assertIn(
            '<ol start="1">',
            render_list(block),
        )

    def test_numeric_custom_start(self):

        block = self.assert_list(
            ["5.", "6.", "7."],
            [5, 6, 7],
        )

        self.assertIn(
            '<ol start="5">',
            render_list(block),
        )

    def test_numeric_zero_start(self):

        self.assert_list(
            ["0.", "1.", "2."],
            [0, 1, 2],
        )

    def test_numeric_gaps(self):

        block = self.assert_list(
            ["1.", "3.", "5."],
            [1, 3, 5],
        )

        html = render_list(block)

        self.assertIn('<li value="3">', html)
        self.assertIn('<li value="5">', html)

    def test_numeric_large_gap(self):

        self.assert_no_list(
            ["1.", "20.", "40."]
        )

    def test_numeric_repeated(self):

        self.assert_no_list(
            ["1.", "1.", "1."]
        )

    def test_numeric_decreasing(self):

        self.assert_no_list(
            ["3.", "2.", "1."]
        )

    def test_numeric_single_item(self):

        self.assert_no_list(["1."])

    def test_numeric_leading_zeroes(self):

        block = self.assert_list(
            ["01.", "02.", "03."],
            [1, 2, 3],
        )

        self.assert_original_markers(block)

    def test_numeric_parentheses(self):

        block = self.assert_list(
            ["1)", "2)", "3)"],
            [1, 2, 3],
        )

        self.assert_original_markers(block)

    def test_numeric_hierarchical(self):

        block = self.assert_list(
            ["1.1.", "1.2.", "1.3."],
            [1, 2, 3],
            depth=2,
        )

        self.assert_original_markers(block)

    def test_numeric_hierarchical_three_levels(self):

        self.assert_list(
            ["2.1.1.", "2.1.2.", "2.1.3."],
            [1, 2, 3],
            depth=3,
        )

    def test_numeric_different_pages(self):

        self.assert_no_list(
            ["1.", "2.", "3."],
            pages=[1, 2, 3],
        )

    def test_numeric_different_indentation(self):

        self.assert_no_list(
            ["1.", "2.", "3."],
            positions=[40, 80, 120],
        )

    def test_numeric_different_fonts(self):

        self.assert_no_list(
            ["1.", "2.", "3."],
            fonts=[10, 15, 20],
        )

    def test_numeric_large_vertical_gap(self):

        self.assert_no_list(
            ["1.", "2.", "3."],
            spacing=100,
        )

    # Alphabetic numbering

    def test_latin_lowercase(self):

        block = self.assert_list(
            ["a.", "b.", "c."],
            [1, 2, 3],
            expected_type="alphabetic",
        )

        self.assertIn(
            '<ol type="a"',
            render_list(block),
        )

    def test_latin_uppercase(self):

        block = self.assert_list(
            ["A.", "B.", "C."],
            [1, 2, 3],
            expected_type="alphabetic",
        )

        self.assertIn(
            '<ol type="A"',
            render_list(block),
        )

    def test_latin_custom_start(self):

        self.assert_list(
            ["d.", "e.", "f."],
            [4, 5, 6],
            expected_type="alphabetic",
        )

    def test_latin_gaps(self):

        block = self.assert_list(
            ["a.", "c.", "e."],
            [1, 3, 5],
            expected_type="alphabetic",
        )

        html = render_list(block)

        self.assertIn('<li value="3">', html)
        self.assertIn('<li value="5">', html)

    def test_latin_extended(self):

        self.assert_list(
            ["z.", "aa.", "ab."],
            [26, 27, 28],
            expected_type="alphabetic",
        )

    def test_latin_extended_uppercase(self):

        self.assert_list(
            ["Z.", "AA.", "AB."],
            [26, 27, 28],
            expected_type="alphabetic",
        )

    def test_latin_parentheses(self):

        block = self.assert_list(
            ["a)", "b)", "c)"],
            [1, 2, 3],
            expected_type="alphabetic",
        )

        self.assert_original_markers(block)

    def test_latin_repeated(self):

        self.assert_no_list(
            ["a.", "a.", "a."]
        )

    def test_latin_decreasing(self):

        self.assert_no_list(
            ["c.", "b.", "a."]
        )

    def test_cyrillic_lowercase(self):

        block = self.assert_list(
            ["а.", "б.", "в."],
            [1, 2, 3],
            expected_type="alphabetic",
        )

        self.assert_original_markers(block)

    def test_cyrillic_uppercase(self):

        block = self.assert_list(
            ["А.", "Б.", "В."],
            [1, 2, 3],
            expected_type="alphabetic",
        )

        self.assert_original_markers(block)

    def test_cyrillic_letter_yo(self):

        self.assert_list(
            ["е.", "ё.", "ж."],
            [6, 7, 8],
            expected_type="alphabetic",
        )

    # Roman numbering

    def test_roman_uppercase(self):

        block = self.assert_list(
            ["I.", "II.", "III."],
            [1, 2, 3],
            expected_type="roman",
        )

        self.assertIn(
            '<ol type="I"',
            render_list(block),
        )

    def test_roman_lowercase(self):

        block = self.assert_list(
            ["i.", "ii.", "iii."],
            [1, 2, 3],
            expected_type="roman",
        )

        self.assertIn(
            '<ol type="i"',
            render_list(block),
        )

    def test_roman_custom_start(self):

        self.assert_list(
            ["IV.", "V.", "VI."],
            [4, 5, 6],
            expected_type="roman",
        )

    def test_roman_subtractive_transition(self):

        self.assert_list(
            ["VIII.", "IX.", "X."],
            [8, 9, 10],
            expected_type="roman",
        )

    def test_roman_gaps(self):

        block = self.assert_list(
            ["I.", "III.", "V."],
            [1, 3, 5],
            expected_type="roman",
        )

        html = render_list(block)

        self.assertIn('<li value="3">', html)
        self.assertIn('<li value="5">', html)

    def test_roman_parentheses(self):

        block = self.assert_list(
            ["I)", "II)", "III)"],
            [1, 2, 3],
            expected_type="roman",
        )

        self.assert_original_markers(block)

    def test_roman_repeated(self):

        self.assert_no_list(
            ["II.", "II.", "II."]
        )

    def test_roman_decreasing(self):

        self.assert_no_list(
            ["III.", "II.", "I."]
        )

    def test_roman_single_item(self):

        self.assert_no_list(["III."])

    def test_roman_different_pages(self):

        self.assert_no_list(
            ["I.", "II.", "III."],
            pages=[1, 2, 3],
        )

    def test_roman_large_vertical_gap(self):

        self.assert_no_list(
            ["I.", "II.", "III."],
            spacing=100,
        )

    def test_roman_roundtrip(self):

        for ordinal in range(1, 4000):

            with self.subTest(ordinal=ordinal):

                marker = roman_marker(ordinal)

                self.assertEqual(
                    roman_ordinal(
                        marker.rstrip(".")
                    ),
                    ordinal,
                )

    def test_invalid_roman_numbers(self):

        for marker in (
            "",
            "IIII",
            "VV",
            "IC",
            "IL",
            "XM",
            "MMMM",
            "Ii",
        ):

            with self.subTest(marker=marker):

                self.assertIsNone(
                    roman_ordinal(marker)
                )

    def test_deterministic_rendering(self):

        scenarios = (
            ["1.", "3.", "5."],
            ["a.", "c.", "e."],
            ["I.", "III.", "V."],
            ["01.", "02.", "03."],
        )

        for markers in scenarios:

            with self.subTest(markers=markers):

                first = self.convert(markers)
                second = self.convert(markers)

                self.assertEqual(
                    render_list(first[0]),
                    render_list(second[0]),
                )


if __name__ == "__main__":
    unittest.main()
