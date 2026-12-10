"""Regression tests for OCR integration and full conversion."""

import hashlib
import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from app.pdf_converter.models import BoundingBox

from app.pdf_converter.article_builder import (
    ArticleBlock,
    ArticleStructure,
)

from app.pdf_converter.article_html import render_article

from app.pdf_converter.page_classifier import (
    PageClassification,
    PageType,
)

from app.pdf_converter.ocr_adapter import (
    AdaptedOCRDocument,
    adapt_ocr_document,
)

from app.pdf_converter.ocr_integration import (
    integrate_ocr_article,
)

from app.pdf_converter.ocr_deduplication import (
    normalize_text,
    overlap_ratio,
    is_duplicate,
    remove_native_duplicates,
)

from app.pdf_converter.ocr_pipeline import (
    run_ocr_pipeline,
)

from app.pdf_converter.extractor import extract_document

from app.pdf_converter.full_service import (
    convert_full_article,
)

from app.pdf_converter.exceptions import (
    PDFExtractionError,
)

from test_pdf_converter_ocr_adapter import make_structure

from test_pdf_converter_full_service import make_text_pdf


class OCRIntegrationTests(unittest.TestCase):

    def setUp(self):

        self.adapted = adapt_ocr_document(
            make_structure([
                ("Инструкция пользователя", 20, 10),
                ("Откройте главное меню", 50, 10),
                ("Выберите нужный документ", 80, 10),
            ])
        )

        self.recognized = (
            self.adapted.pages[0].blocks[0]
        )

        self.native = replace(self.recognized)

        self.native_block = ArticleBlock(
            page_number=1,
            kind=self.native.kind,
            bbox=self.native.bbox,
            content=self.native,
        )

        self.article = ArticleStructure(
            filename=self.adapted.filename,
            title="Test",
            page_count=1,
            blocks=[self.native_block],
            source_line_count=1,
            preserved_line_count=1,
        )

        self.classifications = [
            PageClassification(
                page_number=1,
                page_type=PageType.SCAN,
                requires_ocr=True,
                reason="Test scan",
            )
        ]

    def integrate(self, adapted=None):

        return integrate_ocr_article(
            self.article,
            self.adapted if adapted is None else adapted,
            self.classifications,
        )

    def test_successful_integration(self):

        result = self.integrate()

        self.assertEqual(result.integrated_pages, [1])
        self.assertEqual(result.fallback_pages, [])
        self.assertEqual(result.ocr_word_count, 8)
        self.assertEqual(result.ocr_line_count, 3)

    def test_original_article_unchanged(self):

        self.integrate()

        self.assertEqual(
            self.article.blocks,
            [self.native_block],
        )

        self.assertEqual(
            self.article.source_line_count,
            1,
        )

    def test_missing_ocr_fallback(self):

        result = self.integrate(
            AdaptedOCRDocument(
                filename=self.article.filename,
            )
        )

        self.assertEqual(result.fallback_pages, [1])
        self.assertEqual(result.integrated_pages, [])
        self.assertEqual(
            result.article.blocks,
            self.article.blocks,
        )

        self.assertTrue(result.warnings)

    def test_foreign_document_rejected(self):

        with self.assertRaises(ValueError):

            self.integrate(
                replace(
                    self.adapted,
                    filename="foreign.pdf",
                )
            )

    def test_duplicate_classification_rejected(self):

        with self.assertRaises(ValueError):

            integrate_ocr_article(
                self.article,
                self.adapted,
                self.classifications * 2,
            )

    def test_incomplete_classification_rejected(self):

        with self.assertRaises(ValueError):

            integrate_ocr_article(
                self.article,
                self.adapted,
                [],
            )

    def test_duplicate_page_rejected(self):

        with self.assertRaises(ValueError):

            self.integrate(
                replace(
                    self.adapted,
                    pages=self.adapted.pages * 2,
                )
            )

    def test_unexpected_ocr_page_rejected(self):

        with self.assertRaises(ValueError):

            integrate_ocr_article(
                self.article,
                self.adapted,
                [
                    replace(
                        self.classifications[0],
                        page_type=PageType.TEXT,
                        requires_ocr=False,
                    )
                ],
            )

    def test_invalid_accounting_rejected(self):

        with self.assertRaises(ValueError):

            self.integrate(
                replace(
                    self.adapted,
                    total_words=1000,
                )
            )

    def test_whitespace_normalization(self):

        self.assertEqual(
            normalize_text("  Hello   world\n"),
            "Hello world",
        )

    def test_unicode_normalization(self):

        self.assertEqual(
            normalize_text("е\u0308"),
            "ё",
        )

    def test_identical_geometry(self):

        self.assertEqual(
            overlap_ratio(
                self.native.bbox,
                self.recognized.bbox,
            ),
            1.0,
        )

    def test_exact_duplicate(self):

        self.assertTrue(
            is_duplicate(
                self.native,
                self.recognized,
            )
        )

    def test_different_text_preserved(self):

        self.assertFalse(
            is_duplicate(
                replace(
                    self.native,
                    text="Different text",
                ),
                self.recognized,
            )
        )

    def test_different_position_preserved(self):

        self.assertFalse(
            is_duplicate(
                replace(
                    self.native,
                    bbox=BoundingBox(
                        10, 300, 200, 320
                    ),
                ),
                self.recognized,
            )
        )

    def test_different_page_preserved(self):

        self.assertFalse(
            is_duplicate(
                replace(
                    self.native,
                    page_number=2,
                ),
                self.recognized,
            )
        )

    def test_native_heading_preserved(self):

        heading = replace(
            self.native,
            kind="heading",
            heading_level=1,
        )

        self.assertFalse(
            is_duplicate(
                heading,
                replace(heading),
            )
        )

    def test_native_bold_preserved(self):

        line = self.native.lines[0]

        spans = list(line.line.spans)

        spans[0] = replace(
            spans[0],
            bold=True,
        )

        formatted = replace(
            self.native,
            lines=[
                replace(
                    line,
                    line=replace(
                        line.line,
                        spans=spans,
                    ),
                ),
                *self.native.lines[1:],
            ],
        )

        self.assertFalse(
            is_duplicate(
                formatted,
                self.recognized,
            )
        )

    def test_native_italic_preserved(self):

        line = self.native.lines[0]

        spans = list(line.line.spans)

        spans[0] = replace(
            spans[0],
            italic=True,
        )

        formatted = replace(
            self.native,
            lines=[
                replace(
                    line,
                    line=replace(
                        line.line,
                        spans=spans,
                    ),
                ),
                *self.native.lines[1:],
            ],
        )

        self.assertFalse(
            is_duplicate(
                formatted,
                self.recognized,
            )
        )

    def test_ambiguous_duplicate_preserved(self):

        ambiguous = replace(
            self.adapted,
            pages=[
                replace(
                    self.adapted.pages[0],
                    blocks=[
                        self.recognized,
                        replace(self.recognized),
                    ],
                )
            ],
        )

        result = remove_native_duplicates(
            self.article,
            ambiguous,
        )

        self.assertEqual(
            result.removed_block_count,
            0,
        )

    def test_duplicate_line_accounting(self):

        result = remove_native_duplicates(
            self.article,
            self.adapted,
        )

        self.assertEqual(
            result.removed_block_count,
            1,
        )

        self.assertEqual(
            result.removed_line_count,
            1,
        )

        self.assertEqual(
            result.article.source_line_count,
            0,
        )

        self.assertEqual(
            self.article.source_line_count,
            1,
        )

    def test_duplicate_absent_from_html(self):

        cleaned = remove_native_duplicates(
            self.article,
            self.adapted,
        )

        result = integrate_ocr_article(
            cleaned.article,
            self.adapted,
            self.classifications,
        )

        html = render_article(result.article)

        self.assertEqual(
            html.count("Инструкция пользователя"),
            1,
        )

        self.assertIn(
            "Откройте главное меню",
            html,
        )

        self.assertEqual(
            result.article.source_line_count,
            3,
        )


class OCRPipelineIntegrationTests(unittest.TestCase):

    def setUp(self):

        self.temporary = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.temporary.cleanup
        )

        self.root = Path(self.temporary.name)

        self.source = self.root / "scan.pdf"

        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/"
            "DejaVuSans.ttf",
            44,
        )

        with Image.new(
            "RGB",
            (1240, 1754),
            "white",
        ) as image:

            draw = ImageDraw.Draw(image)

            for index, text in enumerate([
                "Инструкция пользователя",
                "Откройте главное меню",
                "PDF to HTML conversion",
                "Версия программы: 2.0",
            ]):

                draw.text(
                    (100, 180 + index * 90),
                    text,
                    font=font,
                    fill="black",
                )

            image.save(
                self.source,
                format="PDF",
                resolution=150,
            )

        self.document = extract_document(
            self.source
        )

    def test_native_document_skips_ocr(self):

        native = self.root / "native.pdf"

        make_text_pdf(native)

        document = extract_document(native)

        with patch(
            "app.pdf_converter.ocr_pipeline."
            "render_ocr_pages",
            side_effect=AssertionError(
                "OCR must not run"
            ),
        ):

            result = run_ocr_pipeline(
                native,
                document,
                self.root / "workspace",
            )

        self.assertFalse(result.attempted)
        self.assertTrue(result.completed)
        self.assertEqual(result.requested_pages, [])

    def test_pipeline_failure_cleanup(self):

        workspace = self.root / "workspace"

        with patch(
            "app.pdf_converter.ocr_pipeline."
            "render_ocr_pages",
            side_effect=PDFExtractionError(
                "Synthetic failure"
            ),
        ):

            result = run_ocr_pipeline(
                self.source,
                self.document,
                workspace,
            )

        self.assertTrue(result.attempted)
        self.assertFalse(result.completed)
        self.assertEqual(result.failed_pages, [1])
        self.assertEqual(result.processed_pages, [])
        self.assertEqual(list(workspace.iterdir()), [])

    def test_full_automatic_ocr(self):

        checksum = hashlib.sha256(
            self.source.read_bytes()
        ).hexdigest()

        destination = self.root / "automatic"

        result = convert_full_article(
            self.source,
            destination,
        )

        self.assertIsNotNone(result.ocr)
        self.assertTrue(result.ocr.completed)
        self.assertEqual(
            result.ocr.processed_pages,
            [1],
        )

        self.assertIn(
            "PDF to HTML conversion",
            result.html,
        )

        self.assertIn(
            "Инструкция пользователя",
            result.html,
        )

        self.assertIn("<img ", result.html)

        self.assertEqual(
            hashlib.sha256(
                self.source.read_bytes()
            ).hexdigest(),
            checksum,
        )

        self.assertEqual(
            list(destination.glob("pdf-conversion-*")),
            [],
        )

    def test_full_ocr_disabled(self):

        with patch(
            "app.pdf_converter.full_service."
            "run_ocr_pipeline",
            side_effect=AssertionError(
                "OCR must not run"
            ),
        ):

            result = convert_full_article(
                self.source,
                self.root / "disabled",
                enable_ocr=False,
            )

        self.assertIsNone(result.ocr)
        self.assertIn("<img ", result.html)

        self.assertNotIn(
            "PDF to HTML conversion",
            result.html,
        )

    def test_full_failure_preserves_image(self):

        with patch(
            "app.pdf_converter.ocr_pipeline."
            "render_ocr_pages",
            side_effect=PDFExtractionError(
                "Synthetic failure"
            ),
        ):

            result = convert_full_article(
                self.source,
                self.root / "fallback",
            )

        self.assertFalse(result.ocr.completed)
        self.assertEqual(result.ocr.failed_pages, [1])
        self.assertIn("<img ", result.html)
        self.assertTrue(result.warnings)


if __name__ == "__main__":

    unittest.main()
