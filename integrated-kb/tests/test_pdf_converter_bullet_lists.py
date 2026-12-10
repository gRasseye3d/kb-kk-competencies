"""Regression tests for PDF bullet list reconstruction."""

import unittest

from html import escape

from app.content import clean

from app.pdf_converter.bullet_markers import (
    BULLET_MARKERS,
    bullet_family,
    match_bullet,
)

from app.pdf_converter.models import (
    BoundingBox,
    ContentBlock,
    ListBlock,
    StructuredLine,
    TextLine,
)

from app.pdf_converter.paragraphs import (
    reconstruct_blocks,
    starts_list_item,
)

from app.pdf_converter.lists import (
    reconstruct_lists,
)

from app.pdf_converter.html_builder import (
    render_list,
)


class BulletListTests(unittest.TestCase):

    EXPECTED_MARKERS = (
        "•●◦○"
        "▪■□"
        "◆◇"
        "‧∙·"
        "‣►▸▶"
        "➤→"
        "-–—‒"
        "*"
        "✓✔"
        "☐☑"
    )

    def convert(
        self,
        texts,
        *,
        pages=None,
        positions=None,
        fonts=None,
        kinds=None,
        spacing=14,
    ):

        lines = []

        for index, text in enumerate(texts):

            page = pages[index] if pages else 1
            left = positions[index] if positions else 40
            size = fonts[index] if fonts else 10
            kind = kinds[index] if kinds else "paragraph"

            top = 100 + index * spacing

            lines.append(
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
                    kind=kind,
                    heading_level=2 if kind == "heading" else 0,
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

        # Every original content block must survive.
        self.assertEqual(
            len(recovered),
            len(blocks),
        )

        for original, restored in zip(
            blocks,
            recovered,
        ):

            self.assertIs(original, restored)

        # Every original line must survive in source order.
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

    def assert_bullet_list(
        self,
        markers,
        texts=None,
        **options,
    ):

        if texts is None:

            texts = [
                f"Test item {index + 1}"
                for index in range(len(markers))
            ]

        result = self.convert(
            [
                marker + " " + text
                for marker, text in zip(markers, texts)
            ],
            **options,
        )

        self.assertEqual(len(result), 1)

        block = result[0]

        self.assertIsInstance(block, ListBlock)
        self.assertEqual(block.list_type, "unordered")

        self.assertEqual(
            [item.marker for item in block.items],
            list(markers),
        )

        self.assertEqual(
            [item.text for item in block.items],
            texts,
        )

        self.assertTrue(
            all(
                item.ordinal is None
                for item in block.items
            )
        )

        self.assertTrue(
            all(
                item.depth == 1
                for item in block.items
            )
        )

        return block

    def assert_no_list(self, texts, **options):

        result = self.convert(texts, **options)

        self.assertFalse(
            any(
                isinstance(block, ListBlock)
                for block in result
            )
        )

        return result

    def test_supported_marker_inventory(self):

        self.assertEqual(
            BULLET_MARKERS,
            self.EXPECTED_MARKERS,
        )

        self.assertEqual(len(BULLET_MARKERS), 27)
        self.assertEqual(len(set(BULLET_MARKERS)), 27)

    def test_all_marker_candidates(self):

        for marker in self.EXPECTED_MARKERS:

            with self.subTest(marker=marker):

                text = marker + " Test item"

                match = match_bullet(text)

                self.assertIsNotNone(match)

                self.assertEqual(
                    match.groups(),
                    (marker, "Test item"),
                )

                self.assertTrue(
                    starts_list_item(text)
                )

    def test_all_marker_families(self):

        for marker in self.EXPECTED_MARKERS:

            with self.subTest(marker=marker):

                if marker in "☐☑✓✔":
                    expected = "checklist"

                elif marker in "-–—‒":
                    expected = "dash"

                else:
                    expected = "decorative"

                self.assertEqual(
                    bullet_family(marker),
                    expected,
                )

        self.assertIsNone(bullet_family("X"))

    def test_marker_without_separator(self):

        for marker in self.EXPECTED_MARKERS:

            with self.subTest(marker=marker):

                self.assertIsNone(
                    match_bullet(marker + "Text")
                )

    def test_marker_without_content(self):

        for marker in self.EXPECTED_MARKERS:

            with self.subTest(marker=marker):

                self.assertIsNone(
                    match_bullet(marker)
                )

                self.assertIsNone(
                    match_bullet(marker + "   ")
                )

    def test_marker_with_leading_whitespace(self):

        match = match_bullet("   ◆ Test item")

        self.assertIsNotNone(match)

        self.assertEqual(
            match.groups(),
            ("◆", "Test item"),
        )

    def test_standard_bullet_html(self):

        block = self.assert_bullet_list("•••")

        html = render_list(block)

        self.assertTrue(html.startswith("<ul>"))
        self.assertEqual(html.count("<li>"), 3)
        self.assertNotIn("list-marker", html)
        self.assertEqual(clean(html), html)

    def test_all_original_marker_html(self):

        for marker in self.EXPECTED_MARKERS:

            if marker == "•":
                continue

            with self.subTest(marker=marker):

                block = self.assert_bullet_list(
                    marker * 3
                )

                html = render_list(block)

                self.assertTrue(
                    html.startswith(
                        '<ul class="original-markers">'
                    )
                )

                self.assertEqual(
                    html.count(
                        '<span class="list-marker">'
                        + escape(marker)
                        + "</span>"
                    ),
                    3,
                )

                self.assertEqual(
                    html.count("<li>"),
                    3,
                )

                self.assertEqual(clean(html), html)

    def test_mixed_decorative_markers(self):

        block = self.assert_bullet_list(
            "◆◇◆",
            spacing=12,
        )

        self.assertEqual(
            block.marker_style,
            "mixed-bullets",
        )

    def test_mixed_checklist_markers(self):

        block = self.assert_bullet_list(
            "☐☑✓✔",
            spacing=12,
        )

        self.assertEqual(
            block.marker_style,
            "mixed-bullets",
        )

    def test_mixed_dash_markers(self):

        block = self.assert_bullet_list(
            "-–—",
            spacing=12,
        )

        self.assertEqual(
            block.marker_style,
            "mixed-bullets",
        )

    def test_mixed_families_not_combined(self):

        result = self.convert(
            [
                "◆ First item",
                "☐ Second item",
                "— Third item",
            ],
            spacing=12,
        )

        for block in result:

            if isinstance(block, ListBlock):

                families = {
                    bullet_family(item.marker)
                    for item in block.items
                }

                self.assertEqual(len(families), 1)

    def test_single_bullet_preserved(self):

        result = self.assert_no_list(
            ["◆ Single item"]
        )

        self.assertEqual(len(result), 1)

        self.assertIsInstance(
            result[0],
            ContentBlock,
        )

        self.assertEqual(
            result[0].text,
            "◆ Single item",
        )

    def test_hanging_indentation(self):

        result = self.convert(
            [
                "• First item with",
                "continued text",
                "• Second item",
            ],
            positions=[40, 55, 40],
            spacing=12,
        )

        self.assertEqual(len(result), 1)

        block = result[0]

        self.assertIsInstance(block, ListBlock)

        self.assertEqual(
            [item.text for item in block.items],
            [
                "First item with continued text",
                "Second item",
            ],
        )

        self.assertEqual(
            len(block.items[0].source.lines),
            2,
        )

    def test_russian_bullet_text(self):

        self.assert_bullet_list(
            "◆◆",
            [
                "Первый пункт списка",
                "Второй пункт списка",
            ],
        )

    def test_page_boundary(self):

        self.assert_no_list(
            [
                "• First item",
                "• Second item",
            ],
            pages=[1, 2],
        )

    def test_heading_boundary(self):

        result = self.convert(
            [
                "• First item",
                "Section heading",
                "• Second item",
            ],
            kinds=[
                "paragraph",
                "heading",
                "paragraph",
            ],
        )

        self.assertFalse(
            any(
                isinstance(block, ListBlock)
                for block in result
            )
        )

        self.assertTrue(
            any(
                isinstance(block, ContentBlock)
                and block.kind == "heading"
                for block in result
            )
        )

    def test_numeric_false_bullets(self):

        examples = [
            "- 5",
            "– 10.5",
            "— 12,5",
            "‒ 1e-3",
            "- 20%",
            "- 10 kg",
            "- 15 кг",
            "- 20 °C",
            "- 100 руб.",
            "- 30 USD",
        ]

        for text in examples:

            with self.subTest(text=text):

                self.assertIsNone(
                    match_bullet(text)
                )

                self.assertFalse(
                    starts_list_item(text)
                )

    def test_mathematical_false_bullets(self):

        examples = [
            "- 5 + 3",
            "- 10 / 2",
            "— 2 * 5",
            "* 5 + 2",
            "* (2 + 3)",
            "- 5 = 2 + 3",
        ]

        for text in examples:

            with self.subTest(text=text):

                self.assertIsNone(
                    match_bullet(text)
                )

                self.assertFalse(
                    starts_list_item(text)
                )

    def test_unicode_minus_not_bullet(self):

        self.assertIsNone(
            match_bullet("− 10")
        )

    def test_numeric_text_with_description(self):

        examples = [
            "- 5 steps required",
            "- 10 пользователей",
            "• 100",
            "◆ 50%",
        ]

        for text in examples:

            with self.subTest(text=text):

                self.assertIsNotNone(
                    match_bullet(text)
                )

    def test_numeric_paragraphs_not_lists(self):

        self.assert_no_list(
            [
                "- 10 кг",
                "- 20 кг",
                "- 30 кг",
            ]
        )

    def test_html_escaping(self):

        texts = [
            '<script>alert("test")</script>',
            "A & B < C > D",
        ]

        block = self.assert_bullet_list(
            "◆◆",
            texts,
        )

        html = render_list(block)

        for text in texts:

            self.assertIn(
                escape(text),
                html,
            )

        self.assertNotIn("<script>", html)
        self.assertEqual(clean(html), html)

    def test_sanitizer_idempotence(self):

        for markers in (
            "••",
            "◆◆",
            "☐☑",
            "◆◇",
            "-–",
        ):

            with self.subTest(markers=markers):

                block = self.assert_bullet_list(
                    markers,
                    spacing=12,
                )

                html = render_list(block)

                sanitized = clean(html)

                self.assertEqual(sanitized, html)

                self.assertEqual(
                    clean(sanitized),
                    sanitized,
                )


if __name__ == "__main__":
    unittest.main()
