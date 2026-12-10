import hashlib
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app import video_storage_copy as copy
from app.video_storage import StorageError


class VideoStorageCopyTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        root = Path(tmp.name)

        self.source = root / "source"
        self.target = root / "target"

        self.source.mkdir()
        self.target.mkdir()

        self.name = "test.mp4"
        self.content = b"test-video" * 1024

        self.original = self.source / self.name
        self.destination = self.target / self.name

        self.original.write_bytes(self.content)

        self.src = os.open(
            self.source, os.O_RDONLY | os.O_DIRECTORY
        )

        self.dst = os.open(
            self.target, os.O_RDONLY | os.O_DIRECTORY
        )

        self.addCleanup(os.close, self.src)
        self.addCleanup(os.close, self.dst)

    def run_copy(self, **kwargs):
        return copy.copy_verified(
            self.src,
            self.dst,
            self.name,
            **kwargs,
        )

    def assert_target_empty(self):
        self.assertEqual(
            list(self.target.iterdir()), []
        )

    def test_success(self):
        result = self.run_copy()

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

        self.assertEqual(
            result["byte_size"],
            len(self.content),
        )

        self.assertEqual(
            result["sha256"],
            hashlib.sha256(
                self.content
            ).hexdigest(),
        )

        self.assertFalse(result["reused"])

    def test_source_preserved(self):
        self.run_copy()

        self.assertEqual(
            self.original.read_bytes(),
            self.content,
        )

    def test_no_temporary_files(self):
        self.run_copy()

        self.assertEqual(
            list(self.target.iterdir()),
            [self.destination],
        )

    def test_recovery_reuses_verified_file(self):
        self.run_copy()

        inode = self.destination.stat().st_ino

        result = self.run_copy()

        self.assertTrue(result["reused"])

        self.assertEqual(
            self.destination.stat().st_ino,
            inode,
        )

    def test_existing_conflict(self):
        self.destination.write_bytes(b"other")

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assertEqual(
            self.destination.read_bytes(),
            b"other",
        )

    def test_expected_size(self):
        self.run_copy(
            expected_size=len(self.content)
        )

    def test_wrong_size(self):
        with self.assertRaises(StorageError):
            self.run_copy(expected_size=1)

        self.assert_target_empty()

    def test_expected_checksum(self):
        self.run_copy(
            expected_sha256=hashlib.sha256(
                self.content
            ).hexdigest()
        )

    def test_wrong_checksum(self):
        with self.assertRaises(StorageError):
            self.run_copy(
                expected_sha256="0" * 64
            )

        self.assert_target_empty()

    def test_missing_source(self):
        self.original.unlink()

        with self.assertRaises(FileNotFoundError):
            self.run_copy()

        self.assert_target_empty()

    def test_empty_source(self):
        self.original.write_bytes(b"")

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assert_target_empty()

    def test_source_symlink(self):
        self.original.unlink()
        self.original.symlink_to("/etc/passwd")

        with self.assertRaises(OSError):
            self.run_copy()

        self.assert_target_empty()

    def test_target_symlink(self):
        self.destination.symlink_to(self.original)

        with self.assertRaises(OSError):
            self.run_copy()

        self.assertTrue(
            self.destination.is_symlink()
        )

    def test_source_hardlink(self):
        os.link(
            self.original,
            self.source / "other.mp4",
        )

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assert_target_empty()

    def test_target_hardlink(self):
        self.destination.write_bytes(
            self.content
        )

        os.link(
            self.destination,
            self.target / "other.mp4",
        )

        with self.assertRaises(StorageError):
            self.run_copy()

    def test_same_directory(self):
        with self.assertRaises(StorageError):
            copy.copy_verified(
                self.src,
                self.src,
                self.name,
            )

    def test_unsafe_names(self):
        for name in (
            "",
            "../test.mp4",
            "/etc/passwd",
            "nested/test.mp4",
        ):
            with self.subTest(name=name):
                with self.assertRaises(StorageError):
                    copy.copy_verified(
                        self.src,
                        self.dst,
                        name,
                    )

    def test_write_failure_cleanup(self):
        with patch.object(
            copy,
            "write_all",
            side_effect=OSError("test failure"),
        ):
            with self.assertRaises(OSError):
                self.run_copy()

        self.assert_target_empty()

        self.assertEqual(
            self.original.read_bytes(),
            self.content,
        )

    def test_publication_failure_cleanup(self):
        with patch.object(copy, "publish_noreplace",
            side_effect=FileExistsError(),
        ):
            with self.assertRaises(FileExistsError):
                self.run_copy()

        self.assert_target_empty()

    def test_large_file(self):
        content = b"X" * (
            copy.CHUNK_SIZE * 3 + 17
        )

        self.original.write_bytes(content)

        result = self.run_copy()

        self.assertEqual(
            result["byte_size"],
            len(content),
        )

        self.assertEqual(
            self.destination.read_bytes(),
            content,
        )


if __name__ == "__main__":
    unittest.main()
