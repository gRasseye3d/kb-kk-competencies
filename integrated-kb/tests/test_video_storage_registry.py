import unittest

from unittest.mock import patch

from app.video_storage import StorageError
from app.video_storage_registry import (
    configured_roots,
    resolve_location,
    get_active_location,
    get_location,
)


class VideoStorageRegistryTests(unittest.TestCase):

    def setUp(self):
        self.row = {
            "id": "test-id",
            "kind": "video",
            "root_key": "legacy_video",
            "relative_path": "",
        }

    def test_legacy_roots(self):
        roots = configured_roots()

        self.assertIn("legacy_video", roots)
        self.assertIn("legacy_hls", roots)
        self.assertFalse(
            roots["legacy_hls"].writable
        )

    def test_managed_disabled_by_default(self):
        with patch.dict("os.environ", {}, clear=True):
            roots = configured_roots()

            self.assertNotIn("managed_video", roots)
            self.assertNotIn("managed_hls", roots)

    def test_managed_enabled(self):
        with patch.dict(
            "os.environ",
            {
                "KB_MANAGED_VIDEO_STORAGE": "1",
                "KB_MANAGED_HLS_STORAGE": "1",
            },
            clear=True,
        ):
            roots = configured_roots()

            self.assertTrue(
                roots["managed_video"].writable
            )

            self.assertTrue(
                roots["managed_hls"].writable
            )

    def test_resolve_legacy(self):
        location = resolve_location(
            self.row, "video"
        )

        self.assertEqual(
            location.root.key, "legacy_video"
        )

    def test_unknown_root(self):
        self.row["root_key"] = "etc"

        with self.assertRaises(StorageError):
            resolve_location(self.row, "video")

    def test_wrong_kind(self):
        with self.assertRaises(StorageError):
            resolve_location(self.row, "hls")

    def test_wrong_root_kind(self):
        self.row["root_key"] = "legacy_hls"

        with self.assertRaises(StorageError):
            resolve_location(self.row, "video")

    def test_path_traversal(self):
        self.row["relative_path"] = "../etc"

        with self.assertRaises(StorageError):
            resolve_location(self.row, "video")

    def test_missing_location(self):
        with self.assertRaises(StorageError):
            resolve_location(None, "video")

    @patch(
        "app.video_storage_registry.db.query"
    )
    def test_get_active_location(self, query):
        query.return_value = self.row

        location = get_active_location("video")

        self.assertEqual(location.id, "test-id")
        self.assertEqual(
            query.call_args.args[1],
            ("video",),
        )

    @patch(
        "app.video_storage_registry.db.query"
    )
    def test_get_location(self, query):
        query.return_value = self.row

        location = get_location(
            "test-id", "video"
        )

        self.assertEqual(location.id, "test-id")

    @patch(
        "app.video_storage_registry.db.query"
    )
    def test_transaction_forwarded(self, query):
        query.return_value = self.row

        conn = object()

        get_active_location("video", conn=conn)

        self.assertIs(
            query.call_args.kwargs["conn"],
            conn,
        )


if __name__ == "__main__":
    unittest.main()
