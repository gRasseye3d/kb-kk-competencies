"""Conservative eligibility policy for scan image exclusion."""

import math

from dataclasses import dataclass

from .page_classifier import PageType, PageClassification
from .ocr_pipeline import OCRPageQuality
from .ocr_visual_analysis import OCRVisualAnalysis


MIN_WORD_COUNT = 20
MIN_MEAN_CONFIDENCE = 95.0
MIN_WORD_CONFIDENCE = 85.0
MIN_IMAGE_COVERAGE = 0.95


@dataclass(frozen=True, slots=True)
class ScanExclusionDecision:

    page_number: int
    eligible: bool
    reason: str


def assess_scan_exclusion(
    classification: PageClassification,
    quality: OCRPageQuality | None,
    visual: OCRVisualAnalysis | None,
    *,
    integrated: bool,
) -> ScanExclusionDecision:

    number = classification.page_number

    def reject(reason):
        return ScanExclusionDecision(
            page_number=number,
            eligible=False,
            reason=reason,
        )

    if (
        classification.page_type != PageType.SCAN
        or not classification.requires_ocr
    ):
        return reject("Not a scanned page")

    if not integrated:
        return reject("OCR text not integrated")

    if quality is None or visual is None:
        return reject("Missing OCR analysis")

    if (
        quality.page_number != number
        or visual.page_number != number
    ):
        return reject("Page metadata mismatch")

    if (
        classification.visible_image_count != 1
        or classification.significant_image_count != 1
    ):
        return reject("Multiple or missing images")

    coverage = classification.largest_image_coverage

    if not (
        math.isfinite(coverage)
        and MIN_IMAGE_COVERAGE <= coverage <= 1.0
    ):
        return reject("Insufficient image coverage")

    if (
        quality.word_count != visual.word_count
        or quality.word_count < MIN_WORD_COUNT
    ):
        return reject("Insufficient or inconsistent word count")

    if not (
        math.isfinite(quality.mean_confidence)
        and math.isfinite(quality.min_confidence)
        and MIN_MEAN_CONFIDENCE
            <= quality.mean_confidence <= 100
        and MIN_WORD_CONFIDENCE
            <= quality.min_confidence
            <= quality.mean_confidence
    ):
        return reject("Insufficient OCR confidence")

    if quality.low_confidence_words != 0:
        return reject("Low-confidence OCR words")

    if not (
        0 < visual.foreground_pixels
        <= visual.total_pixels
        and 0 <= visual.residual_pixels
        <= visual.foreground_pixels
    ):
        return reject("Invalid visual evidence")

    if visual.residual_pixels != 0:
        return reject("Unrecognized visual content")

    return ScanExclusionDecision(
        page_number=number,
        eligible=True,
        reason="Candidate for reviewed scan exclusion",
    )
