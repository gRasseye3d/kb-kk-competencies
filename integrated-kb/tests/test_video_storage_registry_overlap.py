import os
import tempfile
import unittest

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import db
from app import video_storage_registry as registry
from app import video_storage_guard as guard

from app.video_storage import StorageError
from app.video_storage_overlap import (
    ensure_registry_separation,
)


class RegistryOverlapTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)

        self.a = self.root / "a"
        self.b = self.root / "b"
        self.child = self.a / "child"

        self.a.mkdir()
        self.b.mkdir()
        self.child.mkdir()

        self.location = SimpleNamespace(
            kind="video",
            root=SimpleNamespace(
                key="managed_video",
                path=self.a,
            ),
            relative_path="",
        )

        self.fd = os.open(
            self.a,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        self.addCleanup(os.close, self.fd)

        self.conn = object()

    def check(self, rows, physical=None):

        def resolve(row, kind):
            return SimpleNamespace(
                kind=kind,
                root=SimpleNamespace(
                    key=row["root_key"],
                    path=Path("/virtual") / row["root_key"],
                ),
                relative_path=row["relative_path"],
            )

        @contextmanager
        def opened(location):
            if physical is None:
                raise StorageError(
                    "storage_directory_unavailable"
                )

            fd = os.open(
                physical,
                os.O_RDONLY | os.O_DIRECTORY,
            )

            try:
                yield fd
            finally:
                os.close(fd)

        with patch.object(
            db, "query", return_value=rows,
        ) as query:
            with patch.object(
                registry, "resolve_location",
                side_effect=resolve,
            ):
                with patch.object(
                    guard, "open_verified_location",
                    side_effect=opened,
                ):
                    ensure_registry_separation(
                        self.conn,
                        self.location,
                        self.fd,
                    )

            sql = query.call_args.args[0]

            self.assertNotIn(
                "WHERE root_key",
                sql,
            )

    def row(self, kind="hls", root="managed_hls"):
        return {
            "id": "test",
            "kind": kind,
            "root_key": root,
            "relative_path": "",
        }

    def test_empty_registry(self):
        self.check([])

    def test_existing_registration_reused(self):
        self.check([
            self.row("video", "managed_video"),
        ])

    def test_same_registration_wrong_kind(self):
        with self.assertRaises(StorageError):
            self.check([
                self.row("hls", "managed_video"),
            ])

    def test_cross_root_same_directory(self):
        with self.assertRaises(StorageError):
            self.check([self.row()], self.a)

    def test_cross_root_nested_directory(self):
        with self.assertRaises(StorageError):
            self.check([self.row()], self.child)

    def test_cross_root_independent_directory(self):
        self.check([self.row()], self.b)

    def test_unavailable_registered_location(self):
        with self.assertRaises(StorageError):
            self.check([self.row()])

    def test_transaction_required(self):
        with self.assertRaises(StorageError):
            ensure_registry_separation(
                None, self.location, self.fd,
            )


if __name__ == "__main__":
    unittest.main()
