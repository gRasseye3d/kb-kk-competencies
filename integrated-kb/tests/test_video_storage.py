import os
import tempfile
import unittest

from pathlib import Path

from app.video_storage import (
    StorageError,
    StorageRoot,
    normalize_relative_path,
    open_storage_directory,
    list_storage_directories,
    inspect_storage_directory,
)


class VideoStorageFoundationTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.base = Path(self.temp.name)
        self.path = self.base / "storage"
        self.path.mkdir()

        self.root = StorageRoot(
            "test_video",
            "video",
            self.path,
            True,
        )

    def test_empty_relative_path(self):
        self.assertEqual(
            normalize_relative_path(""), ""
        )

    def test_nested_relative_path(self):
        self.assertEqual(
            normalize_relative_path("archive/2026"),
            "archive/2026",
        )

    def test_absolute_path_rejected(self):
        with self.assertRaises(StorageError):
            normalize_relative_path("/etc")

    def test_parent_traversal_rejected(self):
        for value in ("..", "../etc", "a/../b"):
            with self.subTest(value=value):
                with self.assertRaises(StorageError):
                    normalize_relative_path(value)

    def test_noncanonical_paths_rejected(self):
        for value in (
            "a//b", "a/", "./a",
            "a/./b", "a\\b", "a\x00b"
        ):
            with self.subTest(value=value):
                with self.assertRaises(StorageError):
                    normalize_relative_path(value)

    def test_encoded_traversal_rejected(self):
        for value in ("%2e%2e", "a/%2fetc"):
            with self.assertRaises(StorageError):
                normalize_relative_path(value)

    def test_invalid_type_rejected(self):
        for value in (None, 42, [], {}):
            with self.assertRaises(StorageError):
                normalize_relative_path(value)

    def test_long_component_rejected(self):
        with self.assertRaises(StorageError):
            normalize_relative_path("a" * 129)

    def test_open_root(self):
        with open_storage_directory(
            self.root, "", "video"
        ) as fd:
            self.assertTrue(os.fstat(fd).st_ino)

    def test_open_nested_directory(self):
        (self.path / "archive").mkdir()

        with open_storage_directory(
            self.root, "archive", "video"
        ) as fd:
            self.assertTrue(os.fstat(fd).st_ino)

    def test_missing_directory_rejected(self):
        with self.assertRaises(StorageError):
            with open_storage_directory(
                self.root, "missing", "video"
            ):
                pass

    def test_regular_file_rejected(self):
        (self.path / "file").write_text("test")

        with self.assertRaises(StorageError):
            with open_storage_directory(
                self.root, "file", "video"
            ):
                pass

    def test_symlink_rejected(self):
        (self.path / "link").symlink_to("/etc")

        with self.assertRaises(StorageError):
            with open_storage_directory(
                self.root, "link", "video"
            ):
                pass

    def test_intermediate_symlink_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "nested").mkdir()

        (self.path / "link").symlink_to(outside)

        with self.assertRaises(StorageError):
            with open_storage_directory(
                self.root, "link/nested", "video"
            ):
                pass

    def test_root_symlink_rejected(self):
        link = self.base / "root-link"
        link.symlink_to(self.path)

        root = StorageRoot(
            "linked", "video", link, True
        )

        with self.assertRaises(StorageError):
            with open_storage_directory(
                root, "", "video"
            ):
                pass

    def test_wrong_kind_rejected(self):
        with self.assertRaises(StorageError):
            with open_storage_directory(
                self.root, "", "hls"
            ):
                pass

    def test_filesystem_root_rejected(self):
        root = StorageRoot(
            "unsafe", "video", Path("/"), True
        )

        with self.assertRaises(StorageError):
            with open_storage_directory(
                root, "", "video"
            ):
                pass

    def test_directory_listing(self):
        (self.path / "beta").mkdir()
        (self.path / "alpha").mkdir()
        (self.path / "file").write_text("test")
        (self.path / "link").symlink_to("/etc")

        self.assertEqual(
            list_storage_directories(
                self.root, "", "video"
            ),
            ["alpha", "beta"],
        )

    def test_capacity_information(self):
        info = inspect_storage_directory(
            self.root, "", "video"
        )

        self.assertTrue(info["available"])
        self.assertTrue(info["readable"])
        self.assertGreater(info["total_bytes"], 0)
        self.assertGreaterEqual(info["free_bytes"], 0)

    def test_readonly_root_policy(self):
        root = StorageRoot(
            "readonly", "video", self.path, False
        )

        info = inspect_storage_directory(
            root, "", "video"
        )

        self.assertFalse(info["writable"])


if __name__ == "__main__":
    unittest.main()
