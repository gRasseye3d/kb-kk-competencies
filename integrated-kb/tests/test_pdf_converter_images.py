"""Regression tests for PDF image region extraction."""

import hashlib
import math
import tempfile
import unittest

from pathlib import Path

from PIL import Image

from pypdf import PdfWriter
from pypdf.generic import (
    NameObject,
    NumberObject,
    DictionaryObject,
    DecodedStreamObject,
)

from app.pdf_converter.models import BoundingBox

from app.pdf_converter.images import (
    InvisibleImageRegion,
    calculate_scale,
    clip_bbox,
    extract_document_images,
    MAX_IMAGE_SIDE,
    MAX_IMAGE_PIXELS,
)


def make_image_pdf(path):

    writer = PdfWriter()

    page = writer.add_blank_page(
        width=300,
        height=400,
    )

    image = DecodedStreamObject()

    image.set_data(
        bytes([255, 0, 0]) * 16 * 16
    )

    image.update({
        NameObject("/Type"):
            NameObject("/XObject"),
        NameObject("/Subtype"):
            NameObject("/Image"),
        NameObject("/Width"):
            NumberObject(16),
        NameObject("/Height"):
            NumberObject(16),
        NameObject("/ColorSpace"):
            NameObject("/DeviceRGB"),
        NameObject("/BitsPerComponent"):
            NumberObject(8),
    })

    page[NameObject("/Resources")] = (
        DictionaryObject({
            NameObject("/XObject"):
                DictionaryObject({
                    NameObject("/Im1"):
                        writer._add_object(image),
                }),
        })
    )

    stream = DecodedStreamObject()

    stream.set_data(
        b"q 80 0 0 60 30 250 cm /Im1 Do Q\n"
        b"q 40 0 0 40 280 100 cm /Im1 Do Q\n"
        b"q 20 0 0 20 500 500 cm /Im1 Do Q\n"
    )

    page[NameObject("/Contents")] = (
        writer._add_object(stream)
    )

    with path.open("wb") as output:
        writer.write(output)


class PDFImageTests(unittest.TestCase):

    def test_normal_scale(self):

        self.assertEqual(
            calculate_scale(100, 100),
            2.0,
        )

    def test_large_image_scale(self):

        width = 10000
        height = 8000

        scale = calculate_scale(
            width, height
        )

        self.assertLessEqual(
            width * scale,
            MAX_IMAGE_SIDE,
        )

        self.assertLessEqual(
            height * scale,
            MAX_IMAGE_SIDE,
        )

        self.assertLessEqual(
            width * height * scale**2,
            MAX_IMAGE_PIXELS + 1,
        )

    def test_invalid_scale_dimensions(self):

        for width, height in (
            (0, 100),
            (-1, 100),
            (100, math.inf),
            (math.nan, 100),
        ):

            with self.subTest(
                width=width,
                height=height,
            ):

                with self.assertRaises(ValueError):
                    calculate_scale(
                        width, height
                    )

    def test_visible_bbox(self):

        source = BoundingBox(
            10, 20, 80, 90
        )

        self.assertEqual(
            clip_bbox(source, 100, 100),
            source,
        )

    def test_partial_bbox(self):

        result = clip_bbox(
            BoundingBox(-20, 10, 120, 150),
            100,
            100,
        )

        self.assertEqual(
            result,
            BoundingBox(0, 10, 100, 100),
        )

    def test_invisible_bbox(self):

        for source in (
            BoundingBox(110, 10, 120, 20),
            BoundingBox(-30, 10, -20, 20),
            BoundingBox(10, 110, 20, 120),
            BoundingBox(10, -30, 20, -20),
        ):

            with self.assertRaises(
                InvisibleImageRegion
            ):

                clip_bbox(source, 100, 100)

    def test_invalid_bbox(self):

        for source in (
            BoundingBox(20, 10, 10, 30),
            BoundingBox(10, 30, 20, 10),
            BoundingBox(10, 10, 10, 20),
            BoundingBox(math.nan, 10, 20, 30),
        ):

            with self.assertRaises(ValueError) as error:

                clip_bbox(source, 100, 100)

            self.assertNotIsInstance(
                error.exception,
                InvisibleImageRegion,
            )

    def test_extract_visible_and_partial_images(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)

            source = root / "images.pdf"
            destination = root / "output"

            make_image_pdf(source)

            result = extract_document_images(
                source,
                destination,
            )

            self.assertEqual(
                len(result.images), 2
            )

            self.assertEqual(
                result.skipped_invisible, 1
            )

            self.assertEqual(
                result.skipped_invalid, 0
            )

            self.assertEqual(
                result.warnings, []
            )

            first, second = result.images

            self.assertEqual(
                first.bbox,
                BoundingBox(30, 90, 110, 150),
            )

            self.assertEqual(
                second.bbox,
                BoundingBox(280, 260, 300, 300),
            )

            self.assertEqual(
                (first.width, first.height),
                (160, 120),
            )

            self.assertEqual(
                (second.width, second.height),
                (40, 80),
            )

            for item in result.images:

                path = destination / item.filename

                self.assertTrue(path.is_file())

                with Image.open(path) as image:

                    self.assertEqual(
                        image.format, "PNG"
                    )

                    self.assertEqual(
                        image.size,
                        (item.width, item.height),
                    )

                    center = image.getpixel((
                        image.width // 2,
                        image.height // 2,
                    ))

                    self.assertGreater(
                        center[0], 240
                    )

                    self.assertLess(
                        center[1], 15
                    )

                    self.assertLess(
                        center[2], 15
                    )

                with path.open("rb") as image_file:

                    checksum = hashlib.file_digest(
                        image_file,
                        "sha256",
                    ).hexdigest()

                self.assertEqual(
                    checksum,
                    item.checksum_sha256,
                )

    def test_document_without_images(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)
            source = root / "blank.pdf"

            writer = PdfWriter()

            writer.add_blank_page(
                width=300,
                height=400,
            )

            with source.open("wb") as output:
                writer.write(output)

            result = extract_document_images(
                source,
                root / "output",
            )

            self.assertEqual(result.images, [])
            self.assertEqual(result.warnings, [])
            self.assertEqual(result.skipped_invisible, 0)
            self.assertEqual(result.skipped_invalid, 0)


if __name__ == "__main__":
    unittest.main()
