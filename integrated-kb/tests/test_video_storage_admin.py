import json
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app.handlers import video_storage_admin as api
from app.video_storage import StorageRoot, StorageError


class Request:
    def __init__(self, data=None, roles=None):
        self.data = data or {}

        self.user = {
            "user_id":
                "00000000-0000-4000-8000-000000000001",
            "csrf_token": "test-token",
            "roles": (
                ["admin"] if roles is None else roles
            ),
        }

    def json(self):
        return self.data


class VideoStorageAdminTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()

        self.addCleanup(tmp.cleanup)

        self.path = Path(tmp.name)

        self.root = StorageRoot(
            "managed_video",
            "video",
            self.path,
            True,
        )

        (self.path / ".kb-storage-id").write_text(
            "a" * 64
        )

        roots = patch.object(
            api,
            "configured_roots",
            return_value={
                "managed_video": self.root,
            },
        )

        roots.start()
        self.addCleanup(roots.stop)

        env = patch.dict(
            os.environ,
            {
                "KB_STORAGE_ID_MANAGED_VIDEO":
                    "a" * 64,
            },
        )

        env.start()
        self.addCleanup(env.stop)

    def data(self, **changes):
        return dict({
            "csrf": "test-token",
            "kind": "video",
            "root_key": "managed_video",
            "relative_path": "",
        }, **changes)

    def test_anonymous_denied(self):
        req = Request()
        req.user = None

        for handler in (
            api.settings,
            api.roots,
            api.directories,
            api.validate,
            api.update_settings,
        ):
            with self.assertRaises(PermissionError):
                handler(req)

    def test_non_admin_denied(self):
        req = Request(roles=["employee"])

        for handler in (
            api.settings,
            api.roots,
            api.directories,
            api.validate,
            api.update_settings,
        ):
            with self.assertRaises(PermissionError):
                handler(req)

    def test_missing_csrf(self):
        data = self.data()
        del data["csrf"]

        with self.assertRaises(PermissionError):
            api.validate(Request(data))

    def test_wrong_csrf(self):
        with self.assertRaises(PermissionError):
            api.validate(Request(
                self.data(csrf="invalid")
            ))

    def test_unknown_field(self):
        with self.assertRaises(ValueError):
            api.validate(Request(
                self.data(extra=True)
            ))

    def test_unknown_root(self):
        with self.assertRaises(StorageError):
            api.validate(Request(
                self.data(root_key="system")
            ))

    def test_wrong_kind(self):
        with self.assertRaises(StorageError):
            api.validate(Request(
                self.data(kind="hls")
            ))

    def test_absolute_path(self):
        with self.assertRaises(StorageError):
            api.validate(Request(
                self.data(relative_path="/etc")
            ))

    def test_traversal(self):
        with self.assertRaises(StorageError):
            api.validate(Request(
                self.data(relative_path="../etc")
            ))

    def test_validate_writable(self):
        response = api.validate(
            Request(self.data())
        )

        body = json.loads(response.body)

        self.assertTrue(body["available"])
        self.assertTrue(body["write_verified"])

    def test_missing_directory(self):
        response = api.validate(Request(
            self.data(relative_path="missing")
        ))

        body = json.loads(response.body)

        self.assertFalse(body["available"])

        self.assertFalse(
            (self.path / "missing").exists()
        )

    def test_missing_marker(self):
        (self.path / ".kb-storage-id").unlink()

        response = api.validate(
            Request(self.data())
        )

        self.assertFalse(
            json.loads(response.body)["available"]
        )

    def test_directory_listing(self):
        (self.path / "archive").mkdir()
        (self.path / "file.txt").write_text("test")
        (self.path / "link").symlink_to("/tmp")

        response = api.directories(
            Request(self.data())
        )

        self.assertEqual(
            json.loads(response.body)["directories"],
            ["archive"],
        )

    def test_roots(self):
        response = api.roots(Request())

        roots = json.loads(response.body)["roots"]

        self.assertEqual(len(roots), 1)

        self.assertEqual(
            roots[0]["root_key"],
            "managed_video",
        )

    def test_invalid_revision(self):
        for revision in (True, 0, -1, "1", None):
            with self.assertRaises(ValueError):
                api.update_settings(Request(
                    self.data(
                        expected_revision=revision,
                        mode="keep",
                    )
                ))

    def test_migration_mode_not_enabled(self):
        with self.assertRaises(ValueError):
            api.update_settings(Request(
                self.data(
                    expected_revision=1,
                    mode="move",
                )
            ))


if __name__ == "__main__":
    unittest.main()
