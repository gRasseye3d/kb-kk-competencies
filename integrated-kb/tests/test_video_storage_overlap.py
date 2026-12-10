import os
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace

from app.video_storage import StorageError
from app.video_storage_overlap import (
    ancestor_keys,
    directory_key,
    directories_overlap,
    paths_overlap,
    ensure_distinct_locations,
)


class OverlapTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)
        self.first = self.root / "first"
        self.second = self.root / "second"
        self.child = self.first / "child"

        self.first.mkdir()
        self.second.mkdir()
        self.child.mkdir()

    def open_directory(self, path):
        fd = os.open(
            path,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        self.addCleanup(os.close, fd)
        return fd

    def location(self, path, relative=""):
        return SimpleNamespace(
            root=SimpleNamespace(path=path),
            relative_path=relative,
        )

    def test_same_path(self):
        self.assertTrue(
            paths_overlap(self.first, self.first)
        )

    def test_parent_path(self):
        self.assertTrue(
            paths_overlap(self.first, self.child)
        )

    def test_child_path(self):
        self.assertTrue(
            paths_overlap(self.child, self.first)
        )

    def test_distinct_paths(self):
        self.assertFalse(
            paths_overlap(self.first, self.second)
        )

    def test_similar_prefix(self):
        self.assertFalse(
            paths_overlap("/data/video", "/data/videos")
        )

    def test_same_physical_directory(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.first)

        self.assertTrue(directories_overlap(a, b))

    def test_physical_parent(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.child)

        self.assertTrue(directories_overlap(a, b))
        self.assertTrue(directories_overlap(b, a))

    def test_physical_siblings(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.second)

        self.assertFalse(directories_overlap(a, b))

    def test_ancestor_identity(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.child)

        self.assertIn(
            directory_key(a),
            ancestor_keys(b),
        )

    def test_different_root_same_directory(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.first)

        with self.assertRaises(StorageError):
            ensure_distinct_locations(
                self.location("/virtual/root-a"),
                self.location("/virtual/root-b"),
                a, b,
            )

    def test_different_root_nested_directory(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.child)

        with self.assertRaises(StorageError):
            ensure_distinct_locations(
                self.location("/virtual/root-a"),
                self.location("/virtual/root-b"),
                a, b,
            )

    def test_distinct_locations_allowed(self):
        a = self.open_directory(self.first)
        b = self.open_directory(self.second)

        ensure_distinct_locations(
            self.location(self.first),
            self.location(self.second),
            a, b,
        )


if __name__ == "__main__":
    unittest.main()
