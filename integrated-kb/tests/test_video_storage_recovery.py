import os
import tempfile
import unittest

from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from app import video_storage_copy as copy
from app.video_storage import StorageError

from app.video_storage_recovery import (
    migration_temp_name,
    lock_copy_directory,
    remove_abandoned_copy,
)


class RecoveryTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        root = Path(tmp.name)

        self.source = root / "source"
        self.target = root / "target"

        self.source.mkdir()
        self.target.mkdir()

        self.name = "a" * 32 + ".mp4"
        self.content = b"recovery-test-video"
        self.item_id = str(uuid4())

        self.temp_name = migration_temp_name(
            self.item_id
        )

        self.temp = self.target / self.temp_name

        (self.source / self.name).write_bytes(
            self.content
        )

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

    def run_copy(self):
        return copy.copy_verified(
            self.src,
            self.dst,
            self.name,
            expected_size=len(self.content),
            item_id=self.item_id,
        )

    def test_deterministic_name(self):
        self.assertEqual(
            migration_temp_name(self.item_id),
            self.temp_name,
        )

    def test_invalid_item_id(self):
        with self.assertRaises(StorageError):
            migration_temp_name("../unsafe")

    def test_recover_partial_copy(self):
        self.temp.write_bytes(b"incomplete")

        result = self.run_copy()

        self.assertFalse(result["reused"])
        self.assertFalse(self.temp.exists())

        self.assertEqual(
            (self.target / self.name).read_bytes(),
            self.content,
        )

        self.assertEqual(
            (self.source / self.name).read_bytes(),
            self.content,
        )

    def test_recover_published_copy(self):
        final = self.target / self.name
        final.write_bytes(self.content)

        inode = final.stat().st_ino

        self.temp.write_bytes(b"incomplete")

        result = self.run_copy()

        self.assertTrue(result["reused"])
        self.assertEqual(final.stat().st_ino, inode)
        self.assertFalse(self.temp.exists())

    def test_other_item_preserved(self):
        other = self.target / migration_temp_name(
            uuid4()
        )

        other.write_bytes(b"another-copy")

        self.run_copy()

        self.assertEqual(
            other.read_bytes(),
            b"another-copy",
        )

    def test_concurrent_copy_blocked(self):
        self.temp.write_bytes(b"active-copy")

        with lock_copy_directory(self.dst):
            with self.assertRaises(StorageError):
                self.run_copy()

            self.assertEqual(
                self.temp.read_bytes(),
                b"active-copy",
            )

        self.run_copy()

        self.assertFalse(self.temp.exists())

    def test_symlink_preserved(self):
        original = self.source / self.name
        self.temp.symlink_to(original)

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assertTrue(self.temp.is_symlink())

        self.assertEqual(
            original.read_bytes(),
            self.content,
        )

    def test_hardlink_preserved(self):
        original = self.source / self.name
        os.link(original, self.temp)

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assertTrue(self.temp.exists())
        self.assertEqual(original.stat().st_nlink, 2)

    def test_directory_preserved(self):
        self.temp.mkdir()

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assertTrue(self.temp.is_dir())

    def test_existing_target_conflict(self):
        final = self.target / self.name
        final.write_bytes(b"conflict")

        self.temp.write_bytes(b"incomplete")

        with self.assertRaises(StorageError):
            self.run_copy()

        self.assertEqual(
            final.read_bytes(), b"conflict",
        )

    def test_copy_failure_releases_lock(self):
        with patch.object(
            copy, "write_all",
            side_effect=OSError("simulated failure"),
        ):
            with self.assertRaises(OSError):
                self.run_copy()

        self.assertFalse(self.temp.exists())

        self.run_copy()

    def test_missing_temporary_file(self):
        with lock_copy_directory(self.dst):
            self.assertFalse(
                remove_abandoned_copy(
                    self.dst, self.item_id,
                )
            )


if __name__ == "__main__":
    unittest.main()
