"""Regression tests for lossless PDF image optimization."""

import hashlib
import tempfile
import unittest

from pathlib import Path

from PIL import Image

from app.pdf_converter.models import BoundingBox

from app.pdf_converter.images import (
    ExtractedImage,
    ImageExtractionResult,
)

from app.pdf_converter.image_optimizer import (
    optimize_document_images,
)


class PDFImageOptimizerTests(unittest.TestCase):

    def setUp(self):

        self.temporary = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.temporary.cleanup
        )

        self.root = Path(
            self.temporary.name
        )

        self.source = self.root / "source"
        self.output = self.root / "optimized"

        self.source.mkdir()

        self.extraction = ImageExtractionResult(
            filename="test.pdf"
        )

    def add_image(
        self,
        color=(255, 0, 0),
        size=(100, 80),
        compress_level=6,
        page_number=1,
    ):

        number = len(
            self.extraction.images
        ) + 1

        filename = (
            f"image-{number:04d}.png"
        )

        path = self.source / filename

        with Image.new(
            "RGB", size, color
        ) as image:

            image.save(
                path,
                format="PNG",
                compress_level=compress_level,
            )

        data = path.read_bytes()

        item = ExtractedImage(
            page_number=page_number,
            image_number=number,
            bbox=BoundingBox(
                10,
                number * 20,
                10 + size[0],
                number * 20 + size[1],
            ),
            filename=filename,
            width=size[0],
            height=size[1],
            byte_size=len(data),
            checksum_sha256=hashlib.sha256(
                data
            ).hexdigest(),
        )

        self.extraction.images.append(item)

        return item

    def optimize(self):

        return optimize_document_images(
            self.extraction,
            self.source,
            self.output,
        )

    def test_lossless_optimization(self):

        original = self.add_image(
            compress_level=0
        )

        result = self.optimize()

        self.assertEqual(
            len(result.assets), 1
        )

        self.assertEqual(
            len(result.placements), 1
        )

        self.assertLess(
            result.optimized_bytes,
            result.original_bytes,
        )

        asset = result.assets[0]

        target = self.output / asset.filename

        self.assertEqual(
            hashlib.sha256(
                target.read_bytes()
            ).hexdigest(),
            asset.checksum_sha256,
        )

        with Image.open(
            self.source / original.filename
        ) as before:

            with Image.open(target) as after:

                self.assertEqual(
                    before.mode, after.mode
                )

                self.assertEqual(
                    before.size, after.size
                )

                self.assertEqual(
                    before.tobytes(),
                    after.tobytes(),
                )

    def test_identical_images(self):

        self.add_image()
        self.add_image()
        self.add_image()

        result = self.optimize()

        self.assertEqual(
            len(result.assets), 1
        )

        self.assertEqual(
            len(result.placements), 3
        )

        self.assertEqual(
            result.duplicate_count, 2
        )

        self.assertEqual(
            len(list(
                self.output.glob("*.png")
            )),
            1,
        )

    def test_same_pixels_different_encoding(self):

        first = self.add_image(
            compress_level=0
        )

        second = self.add_image(
            compress_level=9
        )

        self.assertNotEqual(
            first.checksum_sha256,
            second.checksum_sha256,
        )

        result = self.optimize()

        self.assertEqual(
            len(result.assets), 1
        )

        self.assertEqual(
            result.duplicate_count, 1
        )

    def test_preserve_placements(self):

        originals = [
            self.add_image(page_number=1),
            self.add_image(page_number=2),
            self.add_image(page_number=3),
        ]

        result = self.optimize()

        self.assertEqual(
            len(result.placements), 3
        )

        for original, placement in zip(
            originals,
            result.placements,
        ):

            self.assertEqual(
                placement.page_number,
                original.page_number,
            )

            self.assertEqual(
                placement.image_number,
                original.image_number,
            )

            self.assertEqual(
                placement.bbox,
                original.bbox,
            )

            self.assertEqual(
                placement.width,
                original.width,
            )

            self.assertEqual(
                placement.height,
                original.height,
            )

            self.assertEqual(
                placement.asset_filename,
                result.assets[0].filename,
            )

    def test_different_pixels(self):

        self.add_image(
            color=(255, 0, 0)
        )

        self.add_image(
            color=(254, 0, 0)
        )

        result = self.optimize()

        self.assertEqual(
            len(result.assets), 2
        )

        self.assertEqual(
            result.duplicate_count, 0
        )

    def test_different_dimensions(self):

        self.add_image(size=(100, 80))
        self.add_image(size=(80, 100))

        result = self.optimize()

        self.assertEqual(
            len(result.assets), 2
        )

        self.assertEqual(
            result.duplicate_count, 0
        )

    def test_empty_document(self):

        result = self.optimize()

        self.assertEqual(
            result.assets, []
        )

        self.assertEqual(
            result.placements, []
        )

        self.assertEqual(
            result.original_bytes, 0
        )

        self.assertEqual(
            result.optimized_bytes, 0
        )

        self.assertEqual(
            result.saved_bytes, 0
        )

    def test_invalid_checksum(self):

        item = self.add_image()

        item.checksum_sha256 = "0" * 64

        with self.assertRaisesRegex(
            ValueError,
            "checksum mismatch",
        ):

            self.optimize()

    def test_invalid_file_size(self):

        item = self.add_image()

        item.byte_size += 1

        with self.assertRaisesRegex(
            ValueError,
            "size mismatch",
        ):

            self.optimize()

    def test_invalid_filename(self):

        item = self.add_image()

        item.filename = "../outside.png"

        with self.assertRaisesRegex(
            ValueError,
            "Invalid source image filename",
        ):

            self.optimize()

    def test_existing_output_directory(self):

        self.add_image()

        self.output.mkdir()

        sentinel = (
            self.output / "keep.txt"
        )

        sentinel.write_text(
            "preserve",
            encoding="utf-8",
        )

        with self.assertRaises(
            FileExistsError
        ):

            self.optimize()

        self.assertEqual(
            sentinel.read_text(
                encoding="utf-8"
            ),
            "preserve",
        )

    def test_reject_symbolic_link(self):

        item = self.add_image()

        path = self.source / item.filename

        target = self.root / "outside.png"

        path.rename(target)

        path.symlink_to(target)

        with self.assertRaisesRegex(
            ValueError,
            "Invalid source image file",
        ):

            self.optimize()


if __name__ == "__main__":
    unittest.main()
