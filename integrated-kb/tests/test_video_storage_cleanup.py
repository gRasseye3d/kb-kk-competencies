import hashlib
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app.video_storage import StorageError

from app.video_storage_cleanup import (
    remove_verified_source,
)

from app.video_storage_recovery import (
    lock_copy_directory,
)


class CleanupTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        root = Path(tmp.name)

        self.source = root / "source"
        self.target = root / "target"

        self.source.mkdir()
        self.target.mkdir()

        self.name = "a" * 32 + ".mp4"
        self.content = b"verified-video-content"

        self.original = self.source / self.name
        self.copied = self.target / self.name

        self.original.write_bytes(self.content)
        self.copied.write_bytes(self.content)

        self.checksum = hashlib.sha256(
            self.content
        ).hexdigest()

        self.src = os.open(
            self.source,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        self.dst = os.open(
            self.target,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        self.addCleanup(os.close, self.src)
        self.addCleanup(os.close, self.dst)

    def cleanup_source(self):
        return remove_verified_source(
            self.src,
            self.dst,
            self.name,
            len(self.content),
            self.checksum,
        )

    def test_successful_cleanup(self):
        result = self.cleanup_source()

        self.assertTrue(result["deleted"])
        self.assertFalse(self.original.exists())

        self.assertEqual(
            self.copied.read_bytes(),
            self.content,
        )

    def test_repeated_cleanup(self):
        self.cleanup_source()

        result = self.cleanup_source()

        self.assertFalse(result["deleted"])
        self.assertTrue(result["already_missing"])

    def test_missing_target(self):
        self.copied.unlink()

        with self.assertRaises(FileNotFoundError):
            self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_corrupted_target(self):
        self.copied.write_bytes(b"corrupted")

        with self.assertRaises(StorageError):
            self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_corrupted_source(self):
        self.original.write_bytes(b"changed")

        with self.assertRaises(StorageError):
            self.cleanup_source()

        self.assertEqual(
            self.original.read_bytes(),
            b"changed",
        )

    def test_target_symlink(self):
        self.copied.unlink()
        self.copied.symlink_to(self.original)

        with self.assertRaises(
            (StorageError, OSError)
        ):
            self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_source_symlink(self):
        self.original.unlink()
        self.original.symlink_to(self.copied)

        with self.assertRaises(
            (StorageError, OSError)
        ):
            self.cleanup_source()

        self.assertTrue(self.original.is_symlink())

    def test_target_hardlink(self):
        self.copied.unlink()
        os.link(self.original, self.copied)

        with self.assertRaises(StorageError):
            self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_same_directory(self):
        with self.assertRaises(StorageError):
            remove_verified_source(
                self.src,
                self.src,
                self.name,
                len(self.content),
                self.checksum,
            )

        self.assertTrue(self.original.exists())

    def test_invalid_checksum(self):
        with self.assertRaises(StorageError):
            remove_verified_source(
                self.src,
                self.dst,
                self.name,
                len(self.content),
                "invalid",
            )

        self.assertTrue(self.original.exists())

    def test_invalid_size(self):
        with self.assertRaises(StorageError):
            remove_verified_source(
                self.src,
                self.dst,
                self.name,
                0,
                self.checksum,
            )

        self.assertTrue(self.original.exists())

    def test_source_busy(self):
        with lock_copy_directory(self.src):
            with self.assertRaises(StorageError):
                self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_target_busy(self):
        with lock_copy_directory(self.dst):
            with self.assertRaises(StorageError):
                self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_unrelated_file_preserved(self):
        unrelated = self.source / "unrelated.mp4"
        unrelated.write_bytes(b"unrelated")

        self.cleanup_source()

        self.assertEqual(
            unrelated.read_bytes(),
            b"unrelated",
        )

    def test_unlink_failure(self):
        with patch(
            "app.video_storage_cleanup.os.unlink",
            side_effect=PermissionError("denied"),
        ):
            with self.assertRaises(PermissionError):
                self.cleanup_source()

        self.assertTrue(self.original.exists())
        self.assertTrue(self.copied.exists())

    def test_missing_both_copies(self):
        self.original.unlink()
        self.copied.unlink()

        with self.assertRaises(FileNotFoundError):
            self.cleanup_source()

    def test_target_fsync_failure(self):
        with patch(
            "app.video_storage_cleanup.os.fsync",
            side_effect=OSError("disk error"),
        ):
            with self.assertRaises(OSError):
                self.cleanup_source()

        self.assertTrue(self.original.exists())

    def test_unsafe_filename(self):
        with self.assertRaises(StorageError):
            remove_verified_source(
                self.src,
                self.dst,
                "../outside.mp4",
                len(self.content),
                self.checksum,
            )

        self.assertTrue(self.original.exists())


if __name__ == "__main__":
    unittest.main()
