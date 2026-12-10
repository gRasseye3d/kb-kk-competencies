import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app import video_storage_migration as m
from app.video_storage import StorageError


class HLSTargetSafetyTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)

        self.fd = os.open(
            self.root,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        self.addCleanup(os.close, self.fd)

        self.name = "a" * 32
        self.folder = self.root / self.name

        self.video = {
            "id": "video-id",
            "storage_name": self.name + ".mp4",
            "media_type": "video/mp4",
            "byte_size": 100,
        }

        self.job = {
            "kind": "hls",
            "source_location_id": "source",
        }

        self.enterContext(patch.object(
            m.db, "query",
            return_value=[self.video],
        ))

    def make_hls(self):
        self.folder.mkdir()

        (self.folder / "index.m3u8").write_bytes(
            b"#EXTM3U\nsegment_00001.ts\n"
        )

        (self.folder / "segment_00001.ts").write_bytes(
            b"segment"
        )

        return m.inventory(
            "hls", self.fd, [self.video],
        )

    def verify(self, journal):
        m.verify_hls_target(
            object(), self.job, self.fd, journal,
        )

    def test_matching_inventory(self):
        self.verify(self.make_hls())

    def test_no_hls(self):
        self.verify([])

    def test_stale_hls_rejected(self):
        self.make_hls()

        with self.assertRaises(StorageError):
            self.verify([])

    def test_extra_segment_rejected(self):
        journal = self.make_hls()

        (self.folder / "segment_00002.ts").write_bytes(
            b"extra"
        )

        with self.assertRaises(StorageError):
            self.verify(journal)

    def test_missing_segment_rejected(self):
        journal = self.make_hls()

        (self.folder / "segment_00001.ts").unlink()

        with self.assertRaises(StorageError):
            self.verify(journal)

    def test_changed_size_rejected(self):
        journal = self.make_hls()

        (self.folder / "segment_00001.ts").write_bytes(
            b"changed-content"
        )

        with self.assertRaises(StorageError):
            self.verify(journal)

    def test_unknown_file_rejected(self):
        journal = self.make_hls()

        (self.folder / "unknown.txt").write_bytes(b"x")

        with self.assertRaises(StorageError):
            self.verify(journal)

    def test_wrong_video_id_rejected(self):
        journal = self.make_hls()
        journal[0]["video_id"] = "another-video"

        with self.assertRaises(StorageError):
            self.verify(journal)

    def test_symlink_directory_rejected(self):
        self.folder.symlink_to("/tmp")

        with self.assertRaises((StorageError, OSError)):
            self.verify([])

    def test_original_video_not_affected(self):
        self.job["kind"] = "video"
        self.verify([])


if __name__ == "__main__":
    unittest.main()
