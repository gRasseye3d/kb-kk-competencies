import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app import pdf_import_gc as gc


class PDFImportGCTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.pdf_dir = self.root / "pdfs"
        self.image_dir = self.root / "images"

        self.pdf_dir.mkdir()
        self.image_dir.mkdir()

        self.directories = {
            "pdf": self.pdf_dir,
            "image": self.image_dir,
        }

    def remove(self, kind, name):

        return gc.remove_storage_file(
            kind,
            name,
            directories=self.directories,
        )

    def test_valid_pdf_name(self):

        name = "a" * 32 + ".pdf"

        self.assertEqual(
            gc.validate_storage_name("pdf", name),
            name,
        )

    def test_valid_image_name(self):

        name = "b" * 32 + ".png"

        self.assertEqual(
            gc.validate_storage_name("image", name),
            name,
        )

    def test_invalid_storage_names(self):

        for kind, name in (
            ("pdf", "../outside.pdf"),
            ("pdf", "/tmp/outside.pdf"),
            ("pdf", "a" * 32 + ".png"),
            ("image", "a" * 32 + ".pdf"),
            ("image", "A" * 32 + ".png"),
            ("unknown", "a" * 32 + ".pdf"),
        ):

            with self.subTest(kind=kind, name=name):

                with self.assertRaises(ValueError):
                    gc.validate_storage_name(kind, name)

    def test_remove_pdf(self):

        path = self.pdf_dir / ("a" * 32 + ".pdf")
        path.write_bytes(b"PDF")

        self.assertEqual(
            self.remove("pdf", path.name),
            "removed",
        )

        self.assertFalse(path.exists())

    def test_remove_image(self):

        path = self.image_dir / ("b" * 32 + ".png")
        path.write_bytes(b"PNG")

        self.assertEqual(
            self.remove("image", path.name),
            "removed",
        )

        self.assertFalse(path.exists())

    def test_missing_file_is_successful(self):

        self.assertEqual(
            self.remove("pdf", "a" * 32 + ".pdf"),
            "missing",
        )

    def test_symlink_is_rejected(self):

        target = self.root / "protected.txt"
        target.write_text("protected")

        link = self.pdf_dir / ("a" * 32 + ".pdf")
        link.symlink_to(target)

        with self.assertRaises(ValueError):
            self.remove("pdf", link.name)

        self.assertEqual(
            target.read_text(),
            "protected",
        )

        self.assertTrue(link.is_symlink())

    def test_directory_is_rejected(self):

        path = self.pdf_dir / ("a" * 32 + ".pdf")
        path.mkdir()

        with self.assertRaises(ValueError):
            self.remove("pdf", path.name)

        self.assertTrue(path.is_dir())

    def test_symlink_storage_directory_is_rejected(self):

        target = self.root / "other"
        target.mkdir()

        alias = self.root / "alias"
        alias.symlink_to(target, target_is_directory=True)

        with self.assertRaises(OSError):

            gc.remove_storage_file(
                "pdf",
                "a" * 32 + ".pdf",
                directories={"pdf": alias},
            )

    def test_invalid_batch_size(self):

        for size in (0, -1, 101, True, "10"):

            with self.subTest(size=size):

                with self.assertRaises(ValueError):
                    gc.run_cleanup(batch_size=size)

    @patch.object(gc, "process_one_file")
    @patch.object(gc, "enqueue_one_expired_import")
    def test_cleanup_batch(self, enqueue, process):

        enqueue.side_effect = [True, False]

        process.side_effect = [
            "removed",
            "missing",
            "deferred",
            "preserved",
            "idle",
        ]

        self.assertEqual(
            gc.run_cleanup(),
            {
                "imports": 1,
                "removed": 1,
                "missing": 1,
                "deferred": 1,
                "preserved": 1,
            },
        )

    @patch.object(gc, "process_one_file")
    @patch.object(gc, "enqueue_one_expired_import")
    def test_batch_limit(self, enqueue, process):

        enqueue.return_value = True
        process.return_value = "removed"

        result = gc.run_cleanup(batch_size=2)

        self.assertEqual(result["imports"], 2)
        self.assertEqual(result["removed"], 2)

        self.assertEqual(enqueue.call_count, 2)
        self.assertEqual(process.call_count, 2)


if __name__ == "__main__":
    unittest.main()
