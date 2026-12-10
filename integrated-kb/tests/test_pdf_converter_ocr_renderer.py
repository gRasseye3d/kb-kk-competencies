"""Regression tests for bounded OCR page rendering."""

import math
import hashlib
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter

from app.pdf_converter.exceptions import (
    PDFLimitError,
    PDFValidationError,
)

from app.pdf_converter.ocr_renderer import (
    calculate_render_scale,
    render_ocr_pages,
    MAX_IMAGE_SIDE,
    MAX_IMAGE_PIXELS,
)


def make_scan(path, page_count=1):

    images = []

    try:

        for number in range(page_count):

            image = Image.new(
                "RGB",
                (600, 800),
                "white",
            )

            images.append(image)

            draw = ImageDraw.Draw(image)

            draw.text(
                (40, 50),
                f"Scanned document {number + 1}",
                font=ImageFont.load_default(
                    size=28
                ),
                fill="black",
            )

        images[0].save(
            path,
            format="PDF",
            resolution=150,
            save_all=True,
            append_images=images[1:],
        )

    finally:

        for image in images:
            image.close()


def make_blank_pdf(path):

    writer = PdfWriter()

    writer.add_blank_page(
        width=595,
        height=842,
    )

    with path.open("wb") as stream:
        writer.write(stream)


def checksum(path):

    with path.open("rb") as stream:

        return hashlib.file_digest(
            stream,
            "sha256",
        ).hexdigest()


class OCRRendererTests(unittest.TestCase):

    def setUp(self):

        self.temporary = (
            tempfile.TemporaryDirectory()
        )

        self.addCleanup(
            self.temporary.cleanup
        )

        self.root = Path(
            self.temporary.name
        )

        self.source = (
            self.root / "source.pdf"
        )

        self.destination = (
            self.root / "rendered"
        )

    def test_a4_resolution(self):

        scale = calculate_render_scale(
            595, 842
        )

        self.assertAlmostEqual(
            scale * 72,
            300,
        )

    def test_landscape_resolution(self):

        scale = calculate_render_scale(
            842, 595
        )

        self.assertAlmostEqual(
            scale * 72,
            300,
        )

    def test_large_page_side_limit(self):

        scale = calculate_render_scale(
            10000, 2000
        )

        self.assertLessEqual(
            math.ceil(10000 * scale),
            MAX_IMAGE_SIDE,
        )

        self.assertLess(
            scale * 72,
            300,
        )

    def test_large_page_pixel_limit(self):

        scale = calculate_render_scale(
            5000, 5000
        )

        width = math.ceil(
            5000 * scale
        )

        height = math.ceil(
            5000 * scale
        )

        self.assertLessEqual(
            width * height,
            MAX_IMAGE_PIXELS,
        )

    def test_invalid_dimensions(self):

        for value in (
            0,
            -1,
            float("nan"),
            float("inf"),
        ):

            with self.subTest(value=value):

                with self.assertRaises(
                    ValueError
                ):

                    calculate_render_scale(
                        value, 100
                    )

                with self.assertRaises(
                    ValueError
                ):

                    calculate_render_scale(
                        100, value
                    )

    def test_render_scanned_pdf(self):

        make_scan(self.source)

        result = render_ocr_pages(
            self.source,
            self.destination,
        )

        self.assertEqual(
            len(result.pages), 1
        )

        page = result.pages[0]

        self.assertEqual(
            page.page_number, 1
        )

        self.assertEqual(
            page.filename,
            "page-0001.png",
        )

        self.assertAlmostEqual(
            page.dpi, 300
        )

        self.assertTrue(
            (
                self.destination
                / page.filename
            ).is_file()
        )

    def test_rendered_png_properties(self):

        make_scan(self.source)

        result = render_ocr_pages(
            self.source,
            self.destination,
        )

        page = result.pages[0]

        path = (
            self.destination
            / page.filename
        )

        with Image.open(path) as image:

            self.assertEqual(
                image.format, "PNG"
            )

            self.assertEqual(
                image.mode, "RGB"
            )

            self.assertEqual(
                image.size,
                (page.width, page.height),
            )

            self.assertAlmostEqual(
                image.info["dpi"][0],
                page.dpi,
                delta=0.1,
            )

            image.verify()

    def test_checksum_and_byte_size(self):

        make_scan(self.source)

        result = render_ocr_pages(
            self.source,
            self.destination,
        )

        page = result.pages[0]

        path = (
            self.destination
            / page.filename
        )

        self.assertEqual(
            checksum(path),
            page.checksum_sha256,
        )

        self.assertEqual(
            path.stat().st_size,
            page.byte_size,
        )

    def test_total_resource_accounting(self):

        make_scan(
            self.source,
            page_count=2,
        )

        result = render_ocr_pages(
            self.source,
            self.destination,
        )

        self.assertEqual(
            len(result.pages), 2
        )

        self.assertEqual(
            result.total_pixels,
            sum(
                page.width * page.height
                for page in result.pages
            ),
        )

        self.assertEqual(
            result.total_bytes,
            sum(
                page.byte_size
                for page in result.pages
            ),
        )

    def test_page_order(self):

        make_scan(
            self.source,
            page_count=3,
        )

        result = render_ocr_pages(
            self.source,
            self.destination,
        )

        self.assertEqual(
            [
                page.page_number
                for page in result.pages
            ],
            [1, 2, 3],
        )

        self.assertEqual(
            [
                page.filename
                for page in result.pages
            ],
            [
                "page-0001.png",
                "page-0002.png",
                "page-0003.png",
            ],
        )

    def test_blank_pdf_not_rendered(self):

        make_blank_pdf(self.source)

        result = render_ocr_pages(
            self.source,
            self.destination,
        )

        self.assertEqual(
            result.pages, []
        )

        self.assertEqual(
            result.total_pixels, 0
        )

        self.assertEqual(
            result.total_bytes, 0
        )

        self.assertEqual(
            list(
                self.destination.iterdir()
            ),
            [],
        )

    def test_original_pdf_unchanged(self):

        make_scan(self.source)

        original = checksum(self.source)

        render_ocr_pages(
            self.source,
            self.destination,
        )

        self.assertEqual(
            checksum(self.source),
            original,
        )

    def test_existing_destination_preserved(self):

        make_scan(self.source)

        self.destination.mkdir()

        marker = (
            self.destination / "keep.txt"
        )

        marker.write_text(
            "preserve",
            encoding="utf-8",
        )

        with self.assertRaises(
            FileExistsError
        ):

            render_ocr_pages(
                self.source,
                self.destination,
            )

        self.assertEqual(
            marker.read_text(
                encoding="utf-8"
            ),
            "preserve",
        )

    def test_invalid_pdf(self):

        self.source.write_bytes(
            b"Not a PDF"
        )

        with self.assertRaises(
            PDFValidationError
        ):

            render_ocr_pages(
                self.source,
                self.destination,
            )

        self.assertFalse(
            self.destination.exists()
        )

    def test_ocr_page_limit(self):

        make_scan(
            self.source,
            page_count=2,
        )

        with patch(
            "app.pdf_converter.ocr_renderer."
            "MAX_OCR_PAGES",
            1,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                render_ocr_pages(
                    self.source,
                    self.destination,
                )

        self.assertFalse(
            self.destination.exists()
        )

    def test_total_pixel_limit(self):

        make_scan(self.source)

        with patch(
            "app.pdf_converter.ocr_renderer."
            "MAX_TOTAL_PIXELS",
            100,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                render_ocr_pages(
                    self.source,
                    self.destination,
                )

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            list(
                self.root.glob("ocr-render-*")
            ),
            [],
        )

    def test_total_byte_limit(self):

        make_scan(self.source)

        with patch(
            "app.pdf_converter.ocr_renderer."
            "MAX_TOTAL_BYTES",
            100,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                render_ocr_pages(
                    self.source,
                    self.destination,
                )

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            list(
                self.root.glob("ocr-render-*")
            ),
            [],
        )

    def test_cleanup_after_success(self):

        make_scan(self.source)

        render_ocr_pages(
            self.source,
            self.destination,
        )

        self.assertEqual(
            list(
                self.root.glob("ocr-render-*")
            ),
            [],
        )

    def test_cleanup_after_partial_failure(self):

        make_scan(
            self.source,
            page_count=2,
        )

        first = render_ocr_pages(
            self.source,
            self.root / "reference",
        )

        limit = (
            first.pages[0].width
            * first.pages[0].height
        )

        with patch(
            "app.pdf_converter.ocr_renderer."
            "MAX_TOTAL_PIXELS",
            limit,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                render_ocr_pages(
                    self.source,
                    self.destination,
                )

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            list(
                self.root.glob("ocr-render-*")
            ),
            [],
        )

    def test_reduced_resolution_warning(self):

        make_scan(self.source)

        with patch(
            "app.pdf_converter.ocr_renderer."
            "MAX_IMAGE_SIDE",
            500,
        ):

            result = render_ocr_pages(
                self.source,
                self.destination,
            )

        self.assertEqual(
            len(result.pages), 1
        )

        self.assertLess(
            result.pages[0].dpi,
            300,
        )

        self.assertLessEqual(
            max(
                result.pages[0].width,
                result.pages[0].height,
            ),
            500,
        )

        self.assertTrue(
            result.warnings
        )


if __name__ == "__main__":
    unittest.main()
