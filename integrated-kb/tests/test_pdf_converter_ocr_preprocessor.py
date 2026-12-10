"""Regression tests for conservative OCR preprocessing."""

import tempfile
import unittest

from pathlib import Path
from dataclasses import replace
from unittest.mock import patch

from PIL import Image, ImageDraw

from app.pdf_converter.exceptions import (
    PDFLimitError,
)

from app.pdf_converter.ocr_renderer import (
    RenderedOCRPage,
    OCRRenderResult,
)

from app.pdf_converter.ocr_preprocessor import (
    prepare_image,
    preprocess_ocr_pages,
    calculate_checksum,
    validate_dimensions,
)


class OCRPreprocessorTests(unittest.TestCase):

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

        self.source_dir = (
            self.root / "rendered"
        )

        self.source_dir.mkdir()

        self.destination = (
            self.root / "prepared"
        )

        self.page = self.make_page(1)

        self.rendering = OCRRenderResult(
            filename="source.pdf",
            pages=[self.page],
            total_pixels=10000,
            total_bytes=self.page.byte_size,
        )

    def make_page(self, number):

        filename = (
            f"page-{number:04d}.png"
        )

        path = (
            self.source_dir / filename
        )

        with Image.new(
            "RGB",
            (100, 100),
            (210, 210, 210),
        ) as image:

            draw = ImageDraw.Draw(image)

            draw.rectangle(
                (20, 20, 80, 80),
                fill=(110, 110, 110),
            )

            image.save(
                path,
                format="PNG",
                dpi=(300, 300),
            )

        return RenderedOCRPage(
            page_number=number,
            filename=filename,
            width=100,
            height=100,
            page_width=24,
            page_height=24,
            dpi=300,
            scale=300 / 72,
            byte_size=path.stat().st_size,
            checksum_sha256=(
                calculate_checksum(path)
            ),
        )

    def run_preprocessing(
        self,
        mode="grayscale",
    ):

        return preprocess_ocr_pages(
            self.rendering,
            self.source_dir,
            self.destination,
            mode=mode,
        )

    def assert_no_partial_output(self):

        self.assertFalse(
            self.destination.exists()
        )

        self.assertEqual(
            list(
                self.root.glob(
                    "ocr-preprocess-*"
                )
            ),
            [],
        )

    def test_grayscale_mode(self):

        result = self.run_preprocessing()

        self.assertEqual(
            result.mode,
            "grayscale",
        )

        with Image.open(
            self.destination
            / self.page.filename
        ) as image:

            self.assertEqual(
                image.mode, "L"
            )

            self.assertEqual(
                image.getextrema(),
                (110, 210),
            )

    def test_contrast_mode(self):

        self.run_preprocessing(
            mode="contrast"
        )

        with Image.open(
            self.destination
            / self.page.filename
        ) as image:

            self.assertEqual(
                image.getextrema(),
                (0, 255),
            )

    def test_denoise_mode(self):

        self.run_preprocessing(
            mode="denoise"
        )

        with Image.open(
            self.destination
            / self.page.filename
        ) as image:

            self.assertEqual(
                image.mode, "L"
            )

            self.assertEqual(
                image.size,
                (100, 100),
            )

    def test_denoise_removes_isolated_pixel(self):

        with Image.new(
            "RGB",
            (100, 100),
            "white",
        ) as source:

            source.putpixel(
                (50, 50),
                (0, 0, 0),
            )

            with prepare_image(
                source,
                "denoise",
            ) as prepared:

                self.assertEqual(
                    prepared.getpixel(
                        (50, 50)
                    ),
                    255,
                )

            self.assertEqual(
                source.getpixel(
                    (50, 50)
                ),
                (0, 0, 0),
            )

    def test_invalid_mode(self):

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing(
                mode="unsupported"
            )

        self.assert_no_partial_output()

    def test_geometry_preservation(self):

        result = self.run_preprocessing()

        page = result.pages[0]

        for attribute in (
            "width",
            "height",
            "page_width",
            "page_height",
            "dpi",
            "scale",
            "page_number",
        ):

            self.assertEqual(
                getattr(page, attribute),
                getattr(
                    self.page,
                    attribute,
                ),
            )

    def test_png_properties(self):

        self.run_preprocessing()

        with Image.open(
            self.destination
            / self.page.filename
        ) as image:

            self.assertEqual(
                image.format, "PNG"
            )

            self.assertEqual(
                image.mode, "L"
            )

            self.assertEqual(
                image.size,
                (100, 100),
            )

            self.assertAlmostEqual(
                image.info["dpi"][0],
                300,
                delta=0.1,
            )

            image.verify()

    def test_original_image_unchanged(self):

        source = (
            self.source_dir
            / self.page.filename
        )

        original = source.read_bytes()

        self.run_preprocessing(
            mode="denoise"
        )

        self.assertEqual(
            source.read_bytes(),
            original,
        )

    def test_checksum_verification(self):

        result = self.run_preprocessing()

        page = result.pages[0]

        path = (
            self.destination
            / page.filename
        )

        self.assertEqual(
            calculate_checksum(path),
            page.checksum_sha256,
        )

        self.assertEqual(
            page.source_checksum_sha256,
            self.page.checksum_sha256,
        )

    def test_resource_accounting(self):

        second = self.make_page(2)

        self.rendering.pages.append(
            second
        )

        result = self.run_preprocessing()

        self.assertEqual(
            result.total_pixels,
            20000,
        )

        self.assertEqual(
            result.total_bytes,
            sum(
                page.byte_size
                for page in result.pages
            ),
        )

    def test_page_order(self):

        self.rendering.pages.append(
            self.make_page(3)
        )

        result = self.run_preprocessing()

        self.assertEqual(
            [
                page.page_number
                for page in result.pages
            ],
            [1, 3],
        )

    def test_empty_rendering(self):

        self.rendering.pages.clear()

        result = self.run_preprocessing()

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

    def test_existing_destination(self):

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

            self.run_preprocessing()

        self.assertEqual(
            marker.read_text(
                encoding="utf-8"
            ),
            "preserve",
        )

    def test_invalid_filename(self):

        self.rendering.pages[0] = replace(
            self.page,
            filename="../outside.png",
        )

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_duplicate_page_number(self):

        self.rendering.pages.append(
            self.page
        )

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_missing_source_image(self):

        (
            self.source_dir
            / self.page.filename
        ).unlink()

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_symlink_source_rejected(self):

        source = (
            self.source_dir
            / self.page.filename
        )

        target = (
            self.root / "external.png"
        )

        source.rename(target)

        source.symlink_to(target)

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assertTrue(
            target.is_file()
        )

        self.assert_no_partial_output()

    def test_source_size_mismatch(self):

        source = (
            self.source_dir
            / self.page.filename
        )

        with source.open("ab") as stream:

            stream.write(b"modified")

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_source_checksum_mismatch(self):

        self.rendering.pages[0] = replace(
            self.page,
            checksum_sha256="0" * 64,
        )

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_invalid_source_format(self):

        source = (
            self.source_dir
            / self.page.filename
        )

        with Image.new(
            "RGB",
            (100, 100),
            "white",
        ) as image:

            image.save(
                source,
                format="JPEG",
            )

        self.rendering.pages[0] = replace(
            self.page,
            byte_size=source.stat().st_size,
            checksum_sha256=(
                calculate_checksum(source)
            ),
        )

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_image_dimension_mismatch(self):

        self.rendering.pages[0] = replace(
            self.page,
            width=101,
        )

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_invalid_geometry(self):

        for values in (
            {"dpi": 0},
            {"dpi": float("nan")},
            {"scale": -1},
            {"page_width": 0},
            {"page_height": float("inf")},
        ):

            with self.subTest(values=values):

                self.rendering.pages[0] = (
                    replace(
                        self.page,
                        **values,
                    )
                )

                with self.assertRaises(
                    ValueError
                ):

                    self.run_preprocessing()

                self.assert_no_partial_output()

    def test_invalid_dimensions(self):

        for width, height in (
            (0, 100),
            (100, 0),
            (-1, 100),
        ):

            with self.subTest(
                width=width,
                height=height,
            ):

                with self.assertRaises(
                    ValueError
                ):

                    validate_dimensions(
                        width,
                        height,
                    )

    def test_page_limit(self):

        with patch(
            "app.pdf_converter.ocr_preprocessor."
            "MAX_OCR_PAGES",
            0,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                self.run_preprocessing()

        self.assert_no_partial_output()

    def test_image_side_limit(self):

        with patch(
            "app.pdf_converter.ocr_preprocessor."
            "MAX_IMAGE_SIDE",
            50,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                self.run_preprocessing()

        self.assert_no_partial_output()

    def test_image_pixel_limit(self):

        with patch(
            "app.pdf_converter.ocr_preprocessor."
            "MAX_IMAGE_PIXELS",
            5000,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                self.run_preprocessing()

        self.assert_no_partial_output()

    def test_total_pixel_limit(self):

        self.rendering.pages.append(
            self.make_page(2)
        )

        with patch(
            "app.pdf_converter.ocr_preprocessor."
            "MAX_TOTAL_PIXELS",
            10000,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                self.run_preprocessing()

        self.assert_no_partial_output()

    def test_source_byte_limit(self):

        with patch(
            "app.pdf_converter.ocr_preprocessor."
            "MAX_TOTAL_BYTES",
            1,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                self.run_preprocessing()

        self.assert_no_partial_output()

    def test_cleanup_after_success(self):

        self.run_preprocessing()

        self.assertEqual(
            list(
                self.root.glob(
                    "ocr-preprocess-*"
                )
            ),
            [],
        )

    def test_cleanup_after_partial_failure(self):

        second = self.make_page(2)

        self.rendering.pages.append(
            replace(
                second,
                checksum_sha256="0" * 64,
            )
        )

        with self.assertRaises(
            ValueError
        ):

            self.run_preprocessing()

        self.assert_no_partial_output()

    def test_warning_preservation(self):

        self.rendering.warnings.append(
            "Reduced resolution"
        )

        result = self.run_preprocessing()

        self.assertEqual(
            result.warnings,
            ["Reduced resolution"],
        )

        self.assertIsNot(
            result.warnings,
            self.rendering.warnings,
        )


if __name__ == "__main__":
    unittest.main()
