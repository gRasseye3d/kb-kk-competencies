import os
import tempfile
import unittest
from pathlib import Path

from app import video_storage_migration as m
from app.video_storage import StorageError


class VideoStorageMigrationTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.source = Path(tmp.name) / "source"
        self.target = Path(tmp.name) / "target"

        self.source.mkdir()
        self.target.mkdir()

        self.src = os.open(self.source, os.O_RDONLY | os.O_DIRECTORY)
        self.dst = os.open(self.target, os.O_RDONLY | os.O_DIRECTORY)

        self.addCleanup(os.close, self.src)
        self.addCleanup(os.close, self.dst)

        self.name = "a" * 32 + ".mp4"
        self.content = b"test-video-content"
        self.video = {
            "id": "test-video",
            "storage_name": self.name,
            "media_type": "video/mp4",
            "byte_size": len(self.content),
        }
        (self.source / self.name).write_bytes(self.content)

    def make_hls(self):
        folder = self.source / self.name[:32]
        folder.mkdir()
        (folder / "index.m3u8").write_bytes(b'#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:10\n#EXTINF:10.0,\nsegment_00001.ts\n#EXT-X-ENDLIST\n')
        (folder / "segment_00001.ts").write_bytes(b"segment")
        return folder

    def items(self, kind="video"):
        return m.inventory(kind, self.src, [self.video])

    def test_video_column(self):
        self.assertEqual(m.storage_column("video"), "video_storage_id")

    def test_hls_column(self):
        self.assertEqual(m.storage_column("hls"), "hls_storage_id")

    def test_invalid_kind(self):
        with self.assertRaises(StorageError):
            m.storage_column("other")

    def test_video_inventory(self):
        self.assertEqual(self.items()[0]["relative_path"], self.name)

    def test_unknown_file_ignored(self):
        (self.source / "unknown.mp4").write_bytes(b"x")
        self.assertEqual(len(self.items()), 1)

    def test_video_size_mismatch(self):
        self.video["byte_size"] = 1
        with self.assertRaises(StorageError):
            self.items()

    def test_missing_video(self):
        (self.source / self.name).unlink()
        with self.assertRaises(FileNotFoundError):
            self.items()

    def test_video_symlink(self):
        file = self.source / self.name
        file.unlink()
        file.symlink_to("/etc/passwd")
        with self.assertRaises(StorageError):
            self.items()

    def test_video_hardlink(self):
        os.link(self.source / self.name, self.source / "duplicate")
        with self.assertRaises(StorageError):
            self.items()

    def test_missing_hls_allowed(self):
        self.assertEqual(self.items("hls"), [])

    def test_hls_inventory(self):
        self.make_hls()
        self.assertEqual(len(self.items("hls")), 2)

    def test_invalid_hls_filename(self):
        folder = self.make_hls()
        (folder / "unknown.txt").write_bytes(b"x")
        with self.assertRaises(StorageError):
            self.items("hls")

    def test_missing_playlist(self):
        folder = self.make_hls()
        (folder / "index.m3u8").unlink()
        with self.assertRaises(StorageError):
            self.items("hls")

    def test_hls_directory_symlink(self):
        (self.source / self.name[:32]).symlink_to(self.target)
        with self.assertRaises(OSError):
            self.items("hls")

    def copy_and_verify(self, kind, item):
        result = m.copy_item(kind, self.src, self.dst, item)
        item["sha256"] = result["sha256"]
        m.verify_item(kind, self.src, self.dst, item)

    def test_video_copy_and_verify(self):
        self.copy_and_verify("video", self.items()[0])
        self.assertTrue((self.source / self.name).exists())
        self.assertEqual(
            (self.target / self.name).read_bytes(), self.content,
        )

    def test_hls_copy_and_verify(self):
        self.make_hls()
        for item in self.items("hls"):
            self.copy_and_verify("hls", item)
        self.assertTrue(
            (self.target / self.name[:32] / "index.m3u8").exists()
        )

    def test_corrupted_target(self):
        item = self.items()[0]
        self.copy_and_verify("video", item)
        (self.target / self.name).write_bytes(b"corrupted")
        with self.assertRaises(StorageError):
            m.verify_item("video", self.src, self.dst, item)

    def test_unsafe_paths(self):
        for path in ("", "../test.mp4", "/etc/passwd", "nested/test.mp4"):
            with self.subTest(path=path):
                with self.assertRaises(StorageError):
                    m.split_file_path("video", path)


if __name__ == "__main__":
    unittest.main()
