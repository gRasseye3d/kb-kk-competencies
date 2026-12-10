"""Regression tests for nested PDF lists."""

import unittest

from html.parser import HTMLParser

from app.content import clean

from app.pdf_converter.models import (
    BoundingBox,
    ContentBlock,
    ListBlock,
)

from app.pdf_converter.lists import (
    reconstruct_lists,
    _reconstruct_existing_lists,
)

from app.pdf_converter.nested_lists import (
    analyze_nesting,
)

from app.pdf_converter.nested_list_tree import (
    build_nested_tree,
    flatten_tree,
)

from app.pdf_converter.html_builder import (
    render_list,
)


class ListInspector(HTMLParser):

    def __init__(self):
        super().__init__()
        self.stack = []
        self.depths = []

    def handle_starttag(self, tag, attrs):

        if tag in ("ul", "ol"):

            if self.stack:
                assert self.stack[-1] == "li"

            self.stack.append(tag)

        elif tag == "li":

            assert self.stack
            assert self.stack[-1] in ("ul", "ol")

            self.depths.append(
                sum(
                    item in ("ul", "ol")
                    for item in self.stack
                )
            )

            self.stack.append(tag)

    def handle_endtag(self, tag):

        if tag in ("ul", "ol", "li"):

            assert self.stack
            assert self.stack[-1] == tag

            self.stack.pop()


class NestedListTests(unittest.TestCase):

    def make_blocks(self, rows):

        return [
            ContentBlock(
                page_number=1,
                kind="paragraph",
                text=text,
                bbox=BoundingBox(
                    left,
                    100 + index * 14,
                    left + 200,
                    110 + index * 14,
                ),
                font_size=10,
            )
            for index, (left, text)
            in enumerate(rows)
        ]

    def two_levels(self):

        return self.make_blocks([
            (40, "1. Preparation"),
            (60, "• Check data"),
            (60, "• Configure access"),
            (40, "2. Completion"),
        ])

    def three_levels(self):

        return self.make_blocks([
            (40, "1. Preparation"),
            (60, "• Configuration"),
            (80, "a. Access"),
            (80, "b. Settings"),
            (60, "• Verification"),
            (40, "2. Completion"),
        ])

    def get_nested(self, blocks):

        result = reconstruct_lists(blocks)

        nested = [
            block
            for block in result
            if isinstance(block, ListBlock)
            and block.nested_items
        ]

        self.assertEqual(len(nested), 1)

        return nested[0]

    def assert_fallback(self, blocks):

        actual = reconstruct_lists(blocks)

        expected = _reconstruct_existing_lists(
            blocks
        )

        self.assertEqual(actual, expected)

        self.assertFalse(
            any(
                isinstance(block, ListBlock)
                and block.nested_items
                for block in actual
            )
        )

    def assert_depths(self, blocks, expected):

        nested = self.get_nested(blocks)

        nodes = flatten_tree(
            nested.nested_items
        )

        self.assertEqual(
            [node.depth for node in nodes],
            expected,
        )

        inspector = ListInspector()

        inspector.feed(render_list(nested))
        inspector.close()

        self.assertFalse(inspector.stack)

        self.assertEqual(
            inspector.depths,
            expected,
        )

    def test_geometry_two_levels(self):

        result = analyze_nesting(
            self.two_levels()
        )

        self.assertTrue(result.accepted)

        self.assertEqual(
            result.depths,
            (1, 2, 2, 1),
        )

    def test_geometry_three_levels(self):

        result = analyze_nesting(
            self.three_levels()
        )

        self.assertTrue(result.accepted)

        self.assertEqual(
            result.depths,
            (1, 2, 3, 3, 2, 1),
        )

    def test_tree_root_count(self):

        result = build_nested_tree(
            self.two_levels()
        )

        self.assertTrue(result.accepted)

        self.assertEqual(len(result.roots), 2)

        self.assertEqual(
            len(result.roots[0].children),
            2,
        )

    def test_integrated_two_levels(self):

        self.assert_depths(
            self.two_levels(),
            [1, 2, 2, 1],
        )

    def test_integrated_three_levels(self):

        self.assert_depths(
            self.three_levels(),
            [1, 2, 3, 3, 2, 1],
        )

    def test_multiple_parents(self):

        blocks = self.make_blocks([
            (40, "1. First"),
            (60, "• Child A"),
            (60, "• Child B"),
            (40, "2. Second"),
            (60, "• Child C"),
            (60, "• Child D"),
        ])

        self.assert_depths(
            blocks,
            [1, 2, 2, 1, 2, 2],
        )

    def test_source_identity(self):

        blocks = self.three_levels()

        nested = self.get_nested(blocks)

        self.assertEqual(
            len(nested.items),
            len(blocks),
        )

        for item, source in zip(
            nested.items,
            blocks,
            strict=True,
        ):
            self.assertIs(item.source, source)

    def test_tree_flat_item_identity(self):

        nested = self.get_nested(
            self.three_levels()
        )

        nodes = flatten_tree(
            nested.nested_items
        )

        for node, item in zip(
            nodes,
            nested.items,
            strict=True,
        ):
            self.assertIs(node.item, item)

    def test_source_text_preservation(self):

        nested = self.get_nested(
            self.three_levels()
        )

        for item in nested.items:

            actual = " ".join(
                (
                    item.marker + " " + item.text
                ).split()
            )

            expected = " ".join(
                item.source.text.split()
            )

            self.assertEqual(actual, expected)

    def test_no_source_mutation(self):

        blocks = self.three_levels()

        before = repr(blocks)

        reconstruct_lists(blocks)

        self.assertEqual(
            repr(blocks),
            before,
        )

    def test_flat_numbered_fallback(self):

        self.assert_fallback(
            self.make_blocks([
                (40, "1. First"),
                (40, "2. Second"),
                (40, "3. Third"),
            ])
        )

    def test_flat_bullet_fallback(self):

        self.assert_fallback(
            self.make_blocks([
                (40, "◆ First"),
                (40, "◇ Second"),
                (40, "◆ Third"),
            ])
        )

    def test_single_root_fallback(self):

        self.assert_fallback(
            self.make_blocks([
                (40, "1. Parent"),
                (60, "• Child A"),
                (60, "• Child B"),
            ])
        )

    def test_single_child_fallback(self):

        self.assert_fallback(
            self.make_blocks([
                (40, "1. Parent"),
                (60, "• Child"),
                (40, "2. Next parent"),
            ])
        )

    def test_ambiguous_indent_fallback(self):

        self.assert_fallback(
            self.make_blocks([
                (40, "1. Parent"),
                (47, "• Child A"),
                (47, "• Child B"),
                (40, "2. Next parent"),
            ])
        )

    def test_hierarchical_numbering_fallback(self):

        self.assert_fallback(
            self.make_blocks([
                (40, "1. First"),
                (60, "1.1. First section"),
                (60, "1.2. Second section"),
                (40, "2. Second"),
            ])
        )

    def test_cross_page_fallback(self):

        blocks = self.two_levels()

        blocks[2].page_number = 2
        blocks[3].page_number = 2

        self.assert_fallback(blocks)

    def test_surrounding_paragraphs(self):

        blocks = self.make_blocks([
            (40, "Introduction"),
            (40, "1. Preparation"),
            (60, "• Check data"),
            (60, "• Configure access"),
            (40, "2. Completion"),
            (40, "Final paragraph"),
        ])

        result = reconstruct_lists(blocks)

        self.assertEqual(len(result), 3)

        self.assertIs(result[0], blocks[0])

        self.assertIs(result[-1], blocks[-1])

        self.assertIsInstance(
            result[1],
            ListBlock,
        )

        self.assertTrue(
            result[1].nested_items
        )

    def test_custom_markers(self):

        blocks = self.make_blocks([
            (40, "1. Подготовка"),
            (60, "◆ Проверка данных"),
            (60, "◇ Настройка системы"),
            (40, "2. Завершение"),
        ])

        nested = self.get_nested(blocks)

        html = render_list(nested)

        self.assertIn("◆", html)
        self.assertIn("◇", html)

        self.assertIn(
            'class="original-markers"',
            html,
        )

        self.assertEqual(clean(html), html)

    def test_checklist_markers(self):

        blocks = self.make_blocks([
            (40, "1. Tasks"),
            (60, "☑ Completed"),
            (60, "☐ Pending"),
            (40, "2. Results"),
        ])

        html = render_list(
            self.get_nested(blocks)
        )

        self.assertIn("☑", html)
        self.assertIn("☐", html)

        self.assertEqual(clean(html), html)

    def test_sanitizer_compatibility(self):

        html = render_list(
            self.get_nested(
                self.three_levels()
            )
        )

        self.assertEqual(clean(html), html)

        self.assertEqual(
            clean(clean(html)),
            html,
        )

    def test_html_escaping(self):

        blocks = self.make_blocks([
            (40, "1. Preparation"),
            (60, "• <script>alert(1)</script>"),
            (60, "• A & B"),
            (40, "2. Completion"),
        ])

        html = render_list(
            self.get_nested(blocks)
        )

        self.assertNotIn("<script>", html)

        self.assertIn(
            "&lt;script&gt;",
            html,
        )

        self.assertIn("&amp;", html)

    def test_deterministic_html(self):

        blocks = self.three_levels()

        first = render_list(
            self.get_nested(blocks)
        )

        second = render_list(
            self.get_nested(blocks)
        )

        self.assertEqual(first, second)

    def test_real_structure_pattern(self):

        blocks = self.make_blocks([
            (40, "1. First account:"),
            (60, "a. Open editor"),
            (60, "b. Add command"),
            (60, "c. Check tasks"),
            (40, "2. Second account:"),
            (60, "a. Open editor"),
            (60, "b. Add command"),
        ])

        self.assert_depths(
            blocks,
            [1, 2, 2, 2, 1, 2, 2],
        )

        nested = self.get_nested(blocks)

        self.assertEqual(
            [
                item.marker
                for item in nested.items
            ],
            [
                "1.", "a.", "b.", "c.",
                "2.", "a.", "b.",
            ],
        )


if __name__ == "__main__":
    unittest.main()
