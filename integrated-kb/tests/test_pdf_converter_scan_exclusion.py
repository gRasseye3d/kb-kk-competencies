import unittest

from dataclasses import replace
from types import SimpleNamespace

from app.pdf_converter.ocr_scan_exclusion import (
    exclude_confirmed_scans,
)
from app.pdf_converter.ocr_scan_policy import (
    ScanExclusionDecision,
)
from app.pdf_converter.full_service import (
    FullConversionResult,
)
from app.pdf_converter.article_builder import (
    ArticleStructure,
    ArticleBlock,
)
from app.pdf_converter.article_html import render_article
from app.pdf_converter.models import (
    BoundingBox,
    ContentBlock,
)
from app.pdf_converter.image_optimizer import ImagePlacement


class ScanExclusionTests(unittest.TestCase):

    def setUp(self):

        blocks = []
        adapted = []

        for number in (1, 2, 3):

            image_box = BoundingBox(
                0, 0, 600, 800
            )

            text_box = BoundingBox(
                40, 40, 560, 80
            )

            image = ImagePlacement(
                page_number=number,
                image_number=number,
                bbox=image_box,
                asset_filename="a" * 64 + ".png",
                width=1200,
                height=1600,
            )

            text = ContentBlock(
                page_number=number,
                kind="paragraph",
                text=f"Recognized text page {number}",
                bbox=text_box,
            )

            blocks.extend([
                ArticleBlock(
                    page_number=number,
                    kind="image",
                    bbox=image_box,
                    content=image,
                ),
                ArticleBlock(
                    page_number=number,
                    kind="paragraph",
                    bbox=text_box,
                    content=text,
                ),
            ])

            adapted.append(SimpleNamespace(
                page_number=number,
                blocks=[text],
                word_count=30,
            ))

        article = ArticleStructure(
            filename="test.pdf",
            title="Test article",
            page_count=3,
            blocks=blocks,
            image_count=3,
        )

        self.result = FullConversionResult(
            filename="test.pdf",
            title="Test article",
            page_count=3,
            html=render_article(article),
            article=article,
            image_assets=SimpleNamespace(),
            warnings=[],
            ocr=SimpleNamespace(
                processed_pages=[1, 2, 3],
                failed_pages=[],
                adapted=SimpleNamespace(
                    pages=adapted,
                ),
            ),
            scan_exclusion_decisions=[
                ScanExclusionDecision(
                    1, True, "Eligible"
                ),
                ScanExclusionDecision(
                    2, False, "Protected"
                ),
                ScanExclusionDecision(
                    3, True, "Eligible"
                ),
            ],
        )

    def exclude(self, pages):
        return exclude_confirmed_scans(
            self.result, pages
        )

    def test_empty_confirmation(self):
        self.assertIs(
            self.exclude(set()).conversion,
            self.result,
        )

    def test_single_exclusion(self):
        result = self.exclude({1})
        self.assertEqual(result.excluded_pages, (1,))
        self.assertEqual(result.excluded_image_count, 1)
        self.assertEqual(
            result.conversion.article.image_count, 2
        )

    def test_multiple_exclusions(self):
        result = self.exclude({1, 3})
        self.assertEqual(
            result.excluded_pages, (1, 3)
        )
        self.assertEqual(
            result.conversion.article.image_count, 1
        )

    def test_protected_page(self):
        with self.assertRaises(ValueError):
            self.exclude({2})

    def test_atomic_rejection(self):
        with self.assertRaises(ValueError):
            self.exclude({1, 2})

        self.assertEqual(
            self.result.article.image_count, 3
        )

    def test_invalid_page_numbers(self):
        for value in (0, -1, 4, True, "1", 1.5):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.exclude({value})

    def test_original_unchanged(self):
        original_html = self.result.html
        original_blocks = list(
            self.result.article.blocks
        )

        self.exclude({1, 3})

        self.assertEqual(
            self.result.html, original_html
        )
        self.assertEqual(
            self.result.article.blocks,
            original_blocks,
        )
        self.assertEqual(
            self.result.article.image_count, 3
        )

    def test_text_preserved(self):
        updated = self.exclude({1, 3}).conversion

        for number in (1, 2, 3):
            self.assertIn(
                f"Recognized text page {number}",
                updated.html,
            )

    def test_shared_asset_preserved(self):
        updated = self.exclude({1, 3}).conversion

        self.assertIn(
            "a" * 64 + ".png",
            updated.html,
        )
        self.assertIs(
            updated.image_assets,
            self.result.image_assets,
        )

    def test_repeated_exclusion(self):
        updated = self.exclude({1}).conversion

        with self.assertRaises(ValueError):
            exclude_confirmed_scans(updated, {1})

    def test_sequential_exclusion(self):
        first = self.exclude({1}).conversion

        second = exclude_confirmed_scans(
            first, {3}
        ).conversion

        combined = self.exclude({1, 3}).conversion

        self.assertEqual(
            second.html, combined.html
        )

    def test_missing_ocr(self):
        self.result = replace(
            self.result, ocr=None
        )

        with self.assertRaises(ValueError):
            self.exclude({1})

    def test_failed_ocr(self):
        self.result.ocr.failed_pages = [1]

        with self.assertRaises(ValueError):
            self.exclude({1})

    def test_missing_integrated_text(self):
        self.result.article.blocks = [
            block
            for block in self.result.article.blocks
            if not (
                block.page_number == 1
                and block.kind == "paragraph"
            )
        ]

        with self.assertRaises(ValueError):
            self.exclude({1})

    def test_duplicate_decisions(self):
        self.result.scan_exclusion_decisions.append(
            self.result.scan_exclusion_decisions[0]
        )

        with self.assertRaises(ValueError):
            self.exclude({1})

    def test_missing_image(self):
        self.result.article.blocks = [
            block
            for block in self.result.article.blocks
            if not (
                block.page_number == 1
                and block.kind == "image"
            )
        ]

        with self.assertRaises(ValueError):
            self.exclude({1})

    def test_warning_added(self):
        updated = self.exclude({1}).conversion

        self.assertGreater(
            len(updated.warnings),
            len(self.result.warnings),
        )


if __name__ == "__main__":
    unittest.main()
