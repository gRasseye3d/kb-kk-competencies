import hashlib
import tempfile
import unittest

from dataclasses import replace
from pathlib import Path

from PIL import Image

from app.content import clean
from app.pdf_image_storage import (
    store_pdf_images,
    STORAGE_NAME,
)
from app.pdf_image_links import map_image_urls
from app.pdf_converter.image_optimizer import OptimizedAsset


class ImageStorageTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.storage = self.root / "storage"

        self.source.mkdir()
        self.storage.mkdir()

        self.filename = "a" * 64 + ".png"
        self.path = self.source / self.filename

        Image.new(
            "RGB", (120, 80), "white"
        ).save(self.path)

        self.data = self.path.read_bytes()

        self.asset = OptimizedAsset(
            filename=self.filename,
            width=120,
            height=80,
            byte_size=len(self.data),
            checksum_sha256=hashlib.sha256(
                self.data
            ).hexdigest(),
            pixel_sha256="a" * 64,
        )

    def store(self, assets=None):
        return store_pdf_images(
            [self.asset] if assets is None else assets,
            self.source,
            self.storage,
        )

    def test_valid_storage(self):
        item = self.store()[0]

        self.assertTrue(
            STORAGE_NAME.fullmatch(item.storage_name)
        )

        self.assertEqual(
            (self.storage / item.storage_name).read_bytes(),
            self.data,
        )

    def test_empty_assets(self):
        self.assertEqual(self.store([]), [])

    def test_source_unchanged(self):
        self.store()
        self.assertEqual(
            self.path.read_bytes(),
            self.data,
        )

    def test_invalid_filename(self):
        with self.assertRaises(ValueError):
            self.store([
                replace(self.asset, filename="../a.png")
            ])

    def test_invalid_checksum(self):
        with self.assertRaises(ValueError):
            self.store([
                replace(self.asset, checksum_sha256="b" * 64)
            ])

    def test_invalid_size(self):
        with self.assertRaises(ValueError):
            self.store([
                replace(self.asset, byte_size=1)
            ])

    def test_invalid_dimensions(self):
        with self.assertRaises(ValueError):
            self.store([
                replace(self.asset, width=121)
            ])

    def test_invalid_media_type(self):
        with self.assertRaises(ValueError):
            self.store([
                replace(self.asset, media_type="image/jpeg")
            ])

    def test_duplicate_assets(self):
        with self.assertRaises(ValueError):
            self.store([self.asset, self.asset])

    def test_symbolic_link(self):
        name = "b" * 64 + ".png"
        (self.source / name).symlink_to(self.path)

        with self.assertRaises(OSError):
            self.store([
                replace(self.asset, filename=name)
            ])

    def test_partial_cleanup(self):
        existing = self.store()[0]
        before = set(self.storage.iterdir())

        with self.assertRaises(OSError):
            self.store([
                self.asset,
                replace(
                    self.asset,
                    filename="c" * 64 + ".png",
                ),
            ])

        self.assertEqual(
            set(self.storage.iterdir()), before
        )

        self.assertEqual(
            (self.storage / existing.storage_name).read_bytes(),
            self.data,
        )

    def test_protected_url_mapping(self):
        item = self.store()[0]

        html = (
            f'<img src="images/{self.filename}" '
            'alt="Example" width="120" height="80">'
        )

        mapped = map_image_urls(html, [item])

        self.assertEqual(
            mapped,
            html.replace(
                "images/" + self.filename,
                item.url,
            ),
        )

        self.assertIn(
            f'src="{item.url}"',
            clean(mapped),
        )

    def test_repeated_image_mapping(self):
        item = self.store()[0]
        html = f'<img src="images/{self.filename}">'

        self.assertEqual(
            map_image_urls(html * 2, [item]).count(item.url),
            2,
        )

    def test_missing_asset(self):
        with self.assertRaises(ValueError):
            map_image_urls(
                f'<img src="images/{self.filename}">',
                [],
            )

    def test_invalid_image_sources(self):
        for html in (
            '<img src="../image.png">',
            '<img src="https://example.com/a.png">',
            '<img src="data:image/png;base64,AAAA">',
            '<img alt="Example">',
            f'<img src="images/{self.filename}" src="other">',
        ):
            with self.subTest(html=html):
                with self.assertRaises(ValueError):
                    map_image_urls(html, [])

    def test_duplicate_mapping(self):
        item = self.store()[0]

        with self.assertRaises(ValueError):
            map_image_urls("", [item, item])

    def test_plain_text_preserved(self):
        item = self.store()[0]
        html = f"<p>images/{self.filename}</p>"

        self.assertEqual(
            map_image_urls(html, [item]),
            html,
        )

    def test_article_without_images(self):
        html = "<h1>Title</h1><p>Text</p>"

        self.assertEqual(
            map_image_urls(html, []),
            html,
        )


if __name__ == "__main__":
    unittest.main()
