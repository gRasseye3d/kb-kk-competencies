import unittest

from dataclasses import replace

from app.pdf_converter.page_classifier import (
    PageType,
    PageClassification,
)
from app.pdf_converter.ocr_pipeline import OCRPageQuality
from app.pdf_converter.ocr_visual_analysis import (
    OCRVisualAnalysis,
)
from app.pdf_converter.ocr_scan_policy import (
    assess_scan_exclusion,
)


class ScanPolicyTests(unittest.TestCase):

    def setUp(self):
        self.classification = PageClassification(
            page_number=1,
            page_type=PageType.SCAN,
            requires_ocr=True,
            reason="Test scan",
            visible_image_count=1,
            significant_image_count=1,
            largest_image_coverage=1.0,
        )

        self.quality = OCRPageQuality(
            page_number=1,
            word_count=43,
            mean_confidence=96.27,
            min_confidence=94.55,
            low_confidence_words=0,
        )

        self.visual = OCRVisualAnalysis(
            page_number=1,
            word_count=43,
            total_pixels=8_700_000,
            foreground_pixels=181674,
            residual_pixels=0,
        )

    def assess(self, integrated=True):
        return assess_scan_exclusion(
            self.classification,
            self.quality,
            self.visual,
            integrated=integrated,
        )

    def test_text_scan(self):
        self.assertTrue(self.assess().eligible)

    def test_not_integrated(self):
        self.assertFalse(self.assess(False).eligible)

    def test_mixed_page(self):
        self.classification = replace(
            self.classification,
            page_type=PageType.MIXED,
        )
        self.assertFalse(self.assess().eligible)

    def test_missing_quality(self):
        self.quality = None
        self.assertFalse(self.assess().eligible)

    def test_missing_visual_analysis(self):
        self.visual = None
        self.assertFalse(self.assess().eligible)

    def test_foreign_page(self):
        self.visual = replace(
            self.visual, page_number=2
        )
        self.assertFalse(self.assess().eligible)

    def test_multiple_images(self):
        self.classification = replace(
            self.classification,
            visible_image_count=2,
        )
        self.assertFalse(self.assess().eligible)

    def test_insufficient_coverage(self):
        self.classification = replace(
            self.classification,
            largest_image_coverage=0.90,
        )
        self.assertFalse(self.assess().eligible)

    def test_insufficient_words(self):
        self.quality = replace(
            self.quality, word_count=10
        )
        self.visual = replace(
            self.visual, word_count=10
        )
        self.assertFalse(self.assess().eligible)

    def test_word_count_mismatch(self):
        self.visual = replace(
            self.visual, word_count=42
        )
        self.assertFalse(self.assess().eligible)

    def test_low_mean_confidence(self):
        self.quality = replace(
            self.quality, mean_confidence=94.9
        )
        self.assertFalse(self.assess().eligible)

    def test_low_minimum_confidence(self):
        self.quality = replace(
            self.quality, min_confidence=84.9
        )
        self.assertFalse(self.assess().eligible)

    def test_low_confidence_words(self):
        self.quality = replace(
            self.quality, low_confidence_words=1
        )
        self.assertFalse(self.assess().eligible)

    def test_residual_content(self):
        self.visual = replace(
            self.visual, residual_pixels=1
        )
        self.assertFalse(self.assess().eligible)

    def test_empty_page(self):
        self.visual = replace(
            self.visual, foreground_pixels=0
        )
        self.assertFalse(self.assess().eligible)

    def test_invalid_confidence(self):
        self.quality = replace(
            self.quality,
            mean_confidence=float("nan"),
        )
        self.assertFalse(self.assess().eligible)

    def test_invalid_pixel_count(self):
        self.visual = replace(
            self.visual, residual_pixels=-1
        )
        self.assertFalse(self.assess().eligible)

    def test_ocr_not_required(self):
        self.classification = replace(
            self.classification,
            requires_ocr=False,
        )
        self.assertFalse(self.assess().eligible)


if __name__ == "__main__":
    unittest.main()
