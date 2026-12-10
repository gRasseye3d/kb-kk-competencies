"""Regression tests for semantic OCR content adaptation."""

import unittest

from dataclasses import replace
from html.parser import HTMLParser

from app.pdf_converter.models import (
    BoundingBox,
    ListBlock,
)

from app.pdf_converter.ocr_recognizer import (
    OCRWord,
    RecognizedOCRPage,
    OCRRecognitionResult,
)

from app.pdf_converter.ocr_structure import (
    reconstruct_ocr_document,
)

from app.pdf_converter.ocr_adapter import (
    adapt_line,
    adapt_ocr_document,
    detect_heading_level,
    estimate_body_height,
    get_source_blocks,
)

from app.pdf_converter.html_builder import (
    render_content_block,
    render_list,
)


def make_structure(specifications, page_number=1):

    words = []

    for paragraph, specification in enumerate(
        specifications,
        start=1,
    ):

        text, y, height = specification

        x = 20

        for number, token in enumerate(
            text.split(),
            start=1,
        ):

            width = max(
                5,
                len(token) * 4,
            )

            box = BoundingBox(
                x0=x,
                top=y,
                x1=x + width,
                bottom=y + height,
            )

            words.append(
                OCRWord(
                    text=token,
                    confidence=95,
                    page_number=page_number,
                    block_number=1,
                    paragraph_number=paragraph,
                    line_number=1,
                    word_number=number,
                    pixel_bbox=box,
                    bbox=box,
                )
            )

            x += width + 3

    page = RecognizedOCRPage(
        page_number=page_number,
        language="rus+eng",
        width=600,
        height=800,
        page_width=600,
        page_height=800,
        dpi=72,
        words=words,
    )

    return reconstruct_ocr_document(
        OCRRecognitionResult(
            filename="synthetic.pdf",
            language="rus+eng",
            pages=[page],
            total_words=len(words),
        )
    )


def render_blocks(blocks):

    return "\n".join(
        render_list(block)
        if isinstance(block, ListBlock)
        else render_content_block(block)
        for block in blocks
    )


class TextCollector(HTMLParser):

    def __init__(self):

        super().__init__(
            convert_charrefs=True
        )

        self.parts = []

    def handle_data(self, data):

        self.parts.append(data)


class OCRAdapterTests(unittest.TestCase):

    def setUp(self):

        self.structure = make_structure([
            (
                "Инструкция пользователя",
                20, 20,
            ),
            (
                "Описание работы системы",
                55, 10,
            ),
            (
                "Основные настройки",
                80, 15,
            ),
            (
                "Откройте главное меню",
                110, 10,
            ),
            (
                "1. Выберите документ",
                130, 10,
            ),
            (
                "2. Сохраните изменения",
                150, 10,
            ),
            (
                "Проверьте итоговый результат",
                180, 10,
            ),
        ])

        self.result = adapt_ocr_document(
            self.structure
        )

        self.page = self.result.pages[0]

    def test_body_height(self):

        self.assertEqual(
            estimate_body_height(
                self.structure
            ),
            10,
        )

    def test_title_detection(self):

        self.assertEqual(
            self.page.blocks[0]
            .heading_level,
            1,
        )

    def test_section_heading(self):

        self.assertEqual(
            self.page.blocks[2]
            .heading_level,
            2,
        )

    def test_normal_paragraph(self):

        self.assertEqual(
            self.page.blocks[1].kind,
            "paragraph",
        )

    def test_heading_count(self):

        self.assertEqual(
            self.result.total_headings,
            2,
        )

    def test_ordered_list(self):

        self.assertEqual(
            self.result.total_lists,
            1,
        )

        lists = [
            block
            for block in self.page.blocks
            if isinstance(block, ListBlock)
        ]

        self.assertEqual(
            len(lists[0].items),
            2,
        )

    def test_unordered_list(self):

        structure = make_structure([
            ("• Первый элемент", 20, 10),
            ("• Второй элемент", 40, 10),
        ])

        result = adapt_ocr_document(
            structure
        )

        self.assertEqual(
            result.total_lists,
            1,
        )

        html = render_blocks(
            result.pages[0].blocks
        )

        self.assertIn("<ul>", html)
        self.assertEqual(
            html.count("<li>"),
            2,
        )

    def test_word_preservation(self):

        self.assertEqual(
            self.result.total_words,
            self.structure.total_words,
        )

    def test_line_preservation(self):

        self.assertEqual(
            self.result.total_lines,
            self.structure.total_lines,
        )

    def test_source_block_preservation(self):

        sources = get_source_blocks(
            self.page.blocks
        )

        self.assertEqual(
            len(sources),
            7,
        )

        self.assertEqual(
            [
                block.text
                for block in sources
            ],
            [
                paragraph.text
                for paragraph in
                self.structure.pages[0]
                .paragraphs
            ],
        )

    def test_no_invented_styles(self):

        for block in get_source_blocks(
            self.page.blocks
        ):

            for line in block.lines:

                for span in line.line.spans:

                    self.assertFalse(span.bold)
                    self.assertFalse(span.italic)

    def test_insufficient_heading_evidence(self):

        structure = make_structure([
            ("Короткий документ", 20, 20),
        ])

        result = adapt_ocr_document(
            structure
        )

        self.assertEqual(
            result.total_headings,
            0,
        )

        self.assertTrue(
            result.warnings
        )

    def test_list_marker_not_heading(self):

        paragraph = (
            self.structure.pages[0]
            .paragraphs[4]
        )

        self.assertEqual(
            detect_heading_level(
                paragraph,
                body_height=2,
                allow_title=True,
            ),
            0,
        )

    def test_sentence_not_heading(self):

        structure = make_structure([
            (
                "Это обычное предложение.",
                20, 20,
            ),
        ])

        paragraph = (
            structure.pages[0]
            .paragraphs[0]
        )

        self.assertEqual(
            detect_heading_level(
                paragraph,
                body_height=10,
                allow_title=True,
            ),
            0,
        )

    def test_second_page_not_h1(self):

        structure = make_structure(
            [
                (
                    "Заголовок раздела",
                    20, 20,
                ),
            ],
            page_number=2,
        )

        paragraph = (
            structure.pages[0]
            .paragraphs[0]
        )

        self.assertEqual(
            detect_heading_level(
                paragraph,
                body_height=10,
                allow_title=True,
            ),
            2,
        )

    def test_line_geometry_preserved(self):

        original = (
            self.structure.pages[0]
            .lines[0]
        )

        adapted = adapt_line(original)

        self.assertEqual(
            adapted.bbox,
            original.bbox,
        )

        self.assertEqual(
            adapted.text,
            original.text,
        )

    def test_semantic_html(self):

        html = render_blocks(
            self.page.blocks
        )

        self.assertIn(
            "<h1>Инструкция пользователя</h1>",
            html,
        )

        self.assertIn(
            "<h2>Основные настройки</h2>",
            html,
        )

        self.assertIn("<ol", html)

        self.assertEqual(
            html.count("<li>"),
            2,
        )

    def test_html_escaping(self):

        text = "<script>alert(1)</script> & test"

        structure = make_structure([
            (text, 20, 10),
        ])

        result = adapt_ocr_document(
            structure
        )

        html = render_blocks(
            result.pages[0].blocks
        )

        self.assertNotIn(
            "<script>",
            html,
        )

        self.assertIn(
            "&lt;script&gt;",
            html,
        )

        self.assertIn(
            "&amp;",
            html,
        )

        collector = TextCollector()

        collector.feed(html)
        collector.close()

        self.assertEqual(
            "".join(collector.parts),
            text,
        )

    def test_empty_document(self):

        structure = replace(
            self.structure,
            pages=[],
            total_words=0,
            total_lines=0,
            total_paragraphs=0,
        )

        result = adapt_ocr_document(
            structure
        )

        self.assertEqual(result.pages, [])
        self.assertEqual(result.total_words, 0)

    def test_invalid_word_accounting(self):

        structure = replace(
            self.structure,
            total_words=1000,
        )

        with self.assertRaises(ValueError):

            adapt_ocr_document(
                structure
            )

    def test_invalid_line_accounting(self):

        structure = replace(
            self.structure,
            total_lines=1000,
        )

        with self.assertRaises(ValueError):

            adapt_ocr_document(
                structure
            )

    def test_duplicate_page(self):

        structure = replace(
            self.structure,
            pages=[
                self.structure.pages[0],
                self.structure.pages[0],
            ],
        )

        with self.assertRaises(ValueError):

            adapt_ocr_document(
                structure
            )

    def test_warning_deduplication(self):

        self.structure.warnings.append(
            "Low confidence"
        )

        self.structure.pages[0].warnings.append(
            "Low confidence"
        )

        result = adapt_ocr_document(
            self.structure
        )

        self.assertEqual(
            result.warnings.count(
                "Low confidence"
            ),
            1,
        )


if __name__ == "__main__":
    unittest.main()
