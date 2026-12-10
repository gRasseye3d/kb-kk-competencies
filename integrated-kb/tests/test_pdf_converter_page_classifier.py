"""Regression tests for selective OCR page classification."""

import tempfile
import unittest

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.pdf_converter.models import (
    BoundingBox,
    ImageRegion,
    PageContent,
    PDFDocument,
)

from app.pdf_converter.extractor import (
    extract_document,
)

from app.pdf_converter.page_classifier import (
    PageType,
    classify_page,
    classify_document,
    union_area,
)


def make_image(x0, top, x1, bottom):
    return ImageRegion(
        bbox=BoundingBox(x0, top, x1, bottom),
        width=x1 - x0,
        height=bottom - top,
    )


def make_page(text="", images=None, number=1):
    return PageContent(
        number=number,
        width=100,
        height=100,
        text=text,
        images=images or [],
    )


class PageClassifierTests(unittest.TestCase):

    def assert_classification(
        self, page, expected_type, expected_ocr
    ):
        result = classify_page(page)

        self.assertEqual(
            result.page_type,
            expected_type,
        )

        self.assertEqual(
            result.requires_ocr,
            expected_ocr,
        )

        return result

    def test_text_page(self):
        self.assert_classification(
            make_page("Document text"),
            PageType.TEXT,
            False,
        )

    def test_sparse_text(self):
        self.assert_classification(
            make_page("Title"),
            PageType.TEXT,
            False,
        )

    def test_full_page_scan(self):
        self.assert_classification(
            make_page(
                images=[
                    make_image(0, 0, 100, 100)
                ]
            ),
            PageType.SCAN,
            True,
        )

    def test_scan_with_page_number(self):
        self.assert_classification(
            make_page(
                "1",
                [make_image(5, 5, 95, 95)],
            ),
            PageType.SCAN,
            True,
        )

    def test_screenshot_with_caption(self):
        self.assert_classification(
            make_page(
                "Open settings",
                [make_image(10, 10, 60, 60)],
            ),
            PageType.MIXED,
            False,
        )

    def test_image_without_text(self):
        self.assert_classification(
            make_page(
                images=[
                    make_image(10, 10, 60, 60)
                ]
            ),
            PageType.UNKNOWN,
            False,
        )

    def test_existing_text_layer(self):
        self.assert_classification(
            make_page(
                "This page already contains "
                "a sufficiently long text layer.",
                [make_image(0, 0, 100, 100)],
            ),
            PageType.MIXED,
            False,
        )

    def test_blank_page(self):
        self.assert_classification(
            make_page(),
            PageType.UNKNOWN,
            False,
        )

    def test_invisible_image(self):
        result = self.assert_classification(
            make_page(
                "Document",
                [make_image(110, 110, 120, 120)],
            ),
            PageType.TEXT,
            False,
        )

        self.assertEqual(
            result.raw_image_count, 1
        )

        self.assertEqual(
            result.visible_image_count, 0
        )

        self.assertEqual(
            result.image_coverage, 0
        )

    def test_small_decorative_icon(self):
        result = self.assert_classification(
            make_page(
                "Document",
                [make_image(10, 10, 12, 12)],
            ),
            PageType.TEXT,
            False,
        )

        self.assertEqual(
            result.visible_image_count, 1
        )

        self.assertEqual(
            result.significant_image_count, 0
        )

    def test_multiple_screenshots(self):
        result = self.assert_classification(
            make_page(
                "Instruction",
                [
                    make_image(0, 0, 100, 40),
                    make_image(0, 60, 100, 100),
                ],
            ),
            PageType.MIXED,
            False,
        )

        self.assertAlmostEqual(
            result.image_coverage, 0.8
        )

        self.assertAlmostEqual(
            result.largest_image_coverage, 0.4
        )

    def test_overlapping_images(self):
        result = classify_page(
            make_page(
                "Instruction",
                [
                    make_image(0, 0, 60, 100),
                    make_image(40, 0, 100, 100),
                ],
            )
        )

        self.assertAlmostEqual(
            result.image_coverage, 1.0
        )

        self.assertAlmostEqual(
            result.largest_image_coverage, 0.6
        )

        self.assertFalse(
            result.requires_ocr
        )

    def test_duplicate_image_regions(self):
        self.assertEqual(
            union_area([
                (0, 0, 10, 10),
                (0, 0, 10, 10),
            ]),
            100,
        )

    def test_partial_image_clipping(self):
        result = classify_page(
            make_page(
                "Document",
                [make_image(-50, 0, 50, 100)],
            )
        )

        self.assertAlmostEqual(
            result.image_coverage, 0.5
        )

    def test_scan_threshold(self):
        self.assert_classification(
            make_page(
                images=[
                    make_image(0, 0, 100, 80)
                ]
            ),
            PageType.SCAN,
            True,
        )

    def test_below_scan_threshold(self):
        self.assert_classification(
            make_page(
                images=[
                    make_image(0, 0, 100, 79)
                ]
            ),
            PageType.UNKNOWN,
            False,
        )

    def test_text_threshold(self):
        self.assert_classification(
            make_page(
                "A" * 30,
                [make_image(0, 0, 100, 100)],
            ),
            PageType.MIXED,
            False,
        )

    def test_whitespace_only(self):
        self.assert_classification(
            make_page(
                " \n\t ",
                [make_image(0, 0, 100, 100)],
            ),
            PageType.SCAN,
            True,
        )

    def test_invalid_page_dimensions(self):
        for width in (
            0, -1, float("nan"), float("inf")
        ):
            with self.subTest(width=width):
                page = make_page()
                page.width = width

                with self.assertRaises(ValueError):
                    classify_page(page)

    def test_invalid_image_coordinates(self):
        result = classify_page(
            make_page(
                "Document",
                [
                    make_image(
                        float("nan"), 0, 100, 100
                    ),
                    make_image(80, 80, 20, 20),
                ],
            )
        )

        self.assertEqual(
            result.visible_image_count, 0
        )

        self.assertFalse(
            result.requires_ocr
        )

    def test_document_page_order(self):
        document = PDFDocument(
            filename="mixed.pdf",
            page_count=3,
            pages=[
                make_page("Text", number=1),
                make_page(
                    images=[
                        make_image(0, 0, 100, 100)
                    ],
                    number=2,
                ),
                make_page(number=3),
            ],
        )

        results = classify_document(document)

        self.assertEqual(
            [item.page_number for item in results],
            [1, 2, 3],
        )

        self.assertEqual(
            [item.requires_ocr for item in results],
            [False, True, False],
        )

    def test_actual_image_only_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scan.pdf"

            with Image.new(
                "RGB", (1200, 1600), "white"
            ) as image:

                draw = ImageDraw.Draw(image)

                font = ImageFont.load_default(
                    size=40
                )

                draw.text(
                    (100, 100),
                    "Scanned document",
                    fill="black",
                    font=font,
                )

                image.save(
                    path,
                    format="PDF",
                    resolution=150,
                )

            document = extract_document(path)

            self.assertEqual(
                document.page_count, 1
            )

            results = classify_document(document)

            self.assertEqual(
                len(results), 1
            )

            self.assertEqual(
                results[0].page_type,
                PageType.SCAN,
            )

            self.assertTrue(
                results[0].requires_ocr
            )

            self.assertEqual(
                results[0].text_characters, 0
            )

            self.assertAlmostEqual(
                results[0].image_coverage,
                1.0,
                places=4,
            )


if __name__ == "__main__":
    unittest.main()
