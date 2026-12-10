"""Regression tests for OCR structure reconstruction."""

import unittest

from dataclasses import replace

from app.pdf_converter.models import BoundingBox

from app.pdf_converter.ocr_recognizer import (
    OCRWord,
    RecognizedOCRPage,
    OCRRecognitionResult,
)

from app.pdf_converter.ocr_structure import (
    union_bbox,
    build_line,
    build_paragraph,
    reconstruct_ocr_page,
    reconstruct_ocr_document,
)


def make_word(
    text="Текст",
    number=1,
    line=1,
    paragraph=1,
    block=1,
    page=1,
    confidence=95,
    x=10,
    y=10,
    height=10,
    width=20,
):

    box = BoundingBox(
        x0=x,
        top=y,
        x1=x + width,
        bottom=y + height,
    )

    return OCRWord(
        text=text,
        confidence=confidence,
        page_number=page,
        block_number=block,
        paragraph_number=paragraph,
        line_number=line,
        word_number=number,
        pixel_bbox=box,
        bbox=box,
    )


def make_page(words, number=1):

    return RecognizedOCRPage(
        page_number=number,
        language="rus+eng",
        width=600,
        height=800,
        page_width=600,
        page_height=800,
        dpi=72,
        words=words,
    )


def make_recognition(pages):

    return OCRRecognitionResult(
        filename="synthetic.pdf",
        language="rus+eng",
        pages=pages,
        total_words=sum(
            len(page.words)
            for page in pages
        ),
    )


class OCRStructureTests(unittest.TestCase):

    def setUp(self):

        self.words = [
            make_word("Первое", 1),
            make_word(
                "предложение",
                2,
                x=40,
            ),
            make_word(
                "Вторая",
                1,
                line=2,
                y=30,
            ),
            make_word(
                "строка",
                2,
                line=2,
                x=40,
                y=30,
            ),
            make_word(
                "Новый",
                1,
                paragraph=2,
                y=60,
            ),
            make_word(
                "абзац",
                2,
                paragraph=2,
                confidence=45,
                x=40,
                y=60,
            ),
        ]

        self.page = make_page(
            self.words
        )

    def test_union_bbox(self):

        result = union_bbox([
            self.words[0].bbox,
            self.words[1].bbox,
        ])

        self.assertEqual(
            result,
            BoundingBox(
                x0=10,
                top=10,
                x1=60,
                bottom=20,
            ),
        )

    def test_empty_bbox(self):

        with self.assertRaises(ValueError):

            union_bbox([])

    def test_empty_line(self):

        with self.assertRaises(ValueError):

            build_line([])

    def test_empty_paragraph(self):

        with self.assertRaises(ValueError):

            build_paragraph([])

    def test_line_reconstruction(self):

        result = reconstruct_ocr_page(
            self.page
        )

        self.assertEqual(
            len(result.lines),
            3,
        )

        self.assertEqual(
            result.lines[0].text,
            "Первое предложение",
        )

    def test_paragraph_reconstruction(self):

        result = reconstruct_ocr_page(
            self.page
        )

        self.assertEqual(
            len(result.paragraphs),
            2,
        )

        self.assertEqual(
            result.paragraphs[0].text,
            "Первое предложение Вторая строка",
        )

    def test_word_preservation(self):

        result = reconstruct_ocr_page(
            self.page
        )

        restored = [
            word
            for paragraph in result.paragraphs
            for line in paragraph.lines
            for word in line.words
        ]

        self.assertEqual(
            [id(word) for word in restored],
            [id(word) for word in self.words],
        )

    def test_low_confidence_preservation(self):

        result = reconstruct_ocr_page(
            self.page
        )

        self.assertIn(
            "абзац",
            result.text,
        )

        self.assertEqual(
            result.paragraphs[1]
            .low_confidence_words,
            1,
        )

    def test_mean_confidence(self):

        result = reconstruct_ocr_page(
            self.page
        )

        self.assertEqual(
            result.paragraphs[1]
            .mean_confidence,
            70,
        )

    def test_text_height(self):

        result = reconstruct_ocr_page(
            self.page
        )

        self.assertEqual(
            result.lines[0]
            .estimated_text_height,
            10,
        )

    def test_logical_order(self):

        original = reconstruct_ocr_page(
            self.page
        )

        reversed_page = replace(
            self.page,
            words=list(
                reversed(self.words)
            ),
        )

        restored = reconstruct_ocr_page(
            reversed_page
        )

        self.assertEqual(
            original.text,
            restored.text,
        )

    def test_empty_page(self):

        result = reconstruct_ocr_page(
            make_page([])
        )

        self.assertEqual(result.lines, [])
        self.assertEqual(result.paragraphs, [])
        self.assertEqual(result.word_count, 0)
        self.assertEqual(result.text, "")

    def test_duplicate_word(self):

        with self.assertRaises(ValueError):

            reconstruct_ocr_page(
                make_page([
                    self.words[0],
                    self.words[0],
                ])
            )

    def test_foreign_page_word(self):

        with self.assertRaises(ValueError):

            reconstruct_ocr_page(
                make_page([
                    replace(
                        self.words[0],
                        page_number=2,
                    ),
                ])
            )

    def test_invalid_word_geometry(self):

        for box in (
            BoundingBox(-1, 10, 20, 30),
            BoundingBox(10, 10, 700, 30),
            BoundingBox(10, 10, 10, 30),
            BoundingBox(
                float("nan"),
                10,
                20,
                30,
            ),
        ):

            with self.subTest(box=box):

                with self.assertRaises(ValueError):

                    reconstruct_ocr_page(
                        make_page([
                            replace(
                                self.words[0],
                                bbox=box,
                            ),
                        ])
                    )

    def test_invalid_confidence(self):

        for value in (
            -1,
            101,
            float("nan"),
            float("inf"),
        ):

            with self.subTest(value=value):

                with self.assertRaises(ValueError):

                    reconstruct_ocr_page(
                        make_page([
                            replace(
                                self.words[0],
                                confidence=value,
                            ),
                        ])
                    )

    def test_document_page_order(self):

        second = make_page(
            [
                make_word(
                    "Вторая",
                    page=2,
                ),
            ],
            number=2,
        )

        result = reconstruct_ocr_document(
            make_recognition([
                second,
                self.page,
            ])
        )

        self.assertEqual(
            [
                page.page_number
                for page in result.pages
            ],
            [1, 2],
        )

        self.assertEqual(
            result.total_words,
            7,
        )

    def test_duplicate_document_page(self):

        with self.assertRaises(ValueError):

            reconstruct_ocr_document(
                make_recognition([
                    self.page,
                    self.page,
                ])
            )

    def test_document_accounting(self):

        result = reconstruct_ocr_document(
            make_recognition([
                self.page
            ])
        )

        self.assertEqual(result.total_words, 6)
        self.assertEqual(result.total_lines, 3)
        self.assertEqual(result.total_paragraphs, 2)

    def test_invalid_document_accounting(self):

        recognition = make_recognition([
            self.page
        ])

        recognition.total_words = 100

        with self.assertRaises(ValueError):

            reconstruct_ocr_document(
                recognition
            )

    def test_warning_preservation(self):

        self.page.warnings.append(
            "Low confidence"
        )

        result = reconstruct_ocr_page(
            self.page
        )

        self.assertEqual(
            result.warnings,
            ["Low confidence"],
        )

        self.assertIsNot(
            result.warnings,
            self.page.warnings,
        )


if __name__ == "__main__":
    unittest.main()
