import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app import video_storage_atomic as atomic
from app.video_storage import StorageError


class VideoStorageAtomicTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)

        self.fd = os.open(
            self.root,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        self.addCleanup(os.close, self.fd)

        self.source = self.root / "source.tmp"
        self.target = self.root / "target.mp4"

        self.source.write_bytes(b"video-content")

    def publish(self):
        atomic.publish_noreplace(
            self.fd,
            self.source.name,
            self.fd,
            self.target.name,
        )

    def test_upload_temporary_name(self):
        name = "." + "a" * 32 + ".upload"
        temporary = self.root / name
        temporary.write_bytes(b"upload")

        atomic.publish_noreplace(
            self.fd, name,
            self.fd, self.target.name,
        )

        self.assertFalse(temporary.exists())
        self.assertEqual(
            self.target.read_bytes(), b"upload",
        )

    def test_untrusted_hidden_names(self):
        for name in (
            ".secret",
            ".kb-storage-id",
            ".invalid.upload",
            "../.secret",
        ):
            with self.subTest(name=name):
                with self.assertRaises(StorageError):
                    atomic.validate_name(name)

    def test_atomic_publication(self):
        self.publish()

        self.assertFalse(self.source.exists())
        self.assertEqual(
            self.target.read_bytes(),
            b"video-content",
        )

    def test_single_link(self):
        self.publish()

        self.assertEqual(
            self.target.stat().st_nlink, 1,
        )

    def test_existing_target_preserved(self):
        self.target.write_bytes(b"existing")

        with self.assertRaises(FileExistsError):
            self.publish()

        self.assertEqual(
            self.target.read_bytes(),
            b"existing",
        )

        self.assertEqual(
            self.source.read_bytes(),
            b"video-content",
        )

    def test_existing_symlink_preserved(self):
        self.target.symlink_to(self.source)

        with self.assertRaises(FileExistsError):
            self.publish()

        self.assertTrue(self.target.is_symlink())
        self.assertTrue(self.source.exists())

    def test_missing_source(self):
        self.source.unlink()

        with self.assertRaises(FileNotFoundError):
            self.publish()

        self.assertFalse(self.target.exists())

    def test_invalid_names(self):
        for name in (
            "", ".", "..", "../file",
            "/etc/passwd", "nested/file",
        ):
            with self.subTest(name=name):
                with self.assertRaises(StorageError):
                    atomic.publish_noreplace(
                        self.fd,
                        self.source.name,
                        self.fd,
                        name,
                    )

    def test_unavailable_renameat2(self):
        with patch.object(
            atomic, "RENAMEAT2", None,
        ):
            with self.assertRaises(StorageError):
                self.publish()

        self.assertTrue(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_inode_preserved(self):
        inode = self.source.stat().st_ino

        self.publish()

        self.assertEqual(
            self.target.stat().st_ino,
            inode,
        )

    def test_separate_directories(self):
        directory = self.root / "destination"
        directory.mkdir()

        dst = os.open(
            directory,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            atomic.publish_noreplace(
                self.fd,
                self.source.name,
                dst,
                self.target.name,
            )

            self.assertFalse(self.source.exists())

            self.assertEqual(
                (directory / self.target.name).read_bytes(),
                b"video-content",
            )

        finally:
            os.close(dst)


if __name__ == "__main__":
    unittest.main()
