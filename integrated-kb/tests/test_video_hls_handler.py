"""Protected HLS delivery using actual temporary files."""

import tempfile
import unittest
import uuid

from pathlib import Path
from unittest.mock import patch

from app.handlers import video_hls
from app import video_storage_io as storage_io
from app.video_storage import StorageRoot
from app.video_storage_registry import StorageLocation


class Request:
    def __init__(self, user):
        self.user = user


class VideoHLSHandlerTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)
        self.video_id = str(uuid.uuid4())
        self.storage_name = uuid.uuid4().hex + ".mp4"
        self.user = {"user_id": str(uuid.uuid4())}

        self.location = StorageLocation(
            "17000000-0000-4000-8000-000000000002",
            "hls",
            StorageRoot(
                "legacy_hls", "hls", self.root, False
            ),
            "",
        )

        self.video = {
            "id": self.video_id,
            "uploaded_by": self.user["user_id"],
            "page_id": None,
            "storage_name": self.storage_name,
            "media_type": "video/mp4",
            "byte_size": 1024,
            "hls_storage_id": self.location.id,
        }

        self.folder = (
            self.root / self.storage_name[:32]
        )

        self.folder.mkdir()

        (self.folder / "index.m3u8").write_bytes(
            b"#EXTM3U\n#EXTINF:5,\nsegment_00000.ts\n"
        )

        (self.folder / "segment_00000.ts").write_bytes(
            b"test-segment"
        )

        access = patch.object(
            video_hls,
            "get_accessible_video",
            return_value=self.video,
        )

        self.access = access.start()
        self.addCleanup(access.stop)

        location = patch.object(
            storage_io,
            "get_location",
            return_value=self.location,
        )

        self.registry = location.start()
        self.addCleanup(location.stop)

    def get(self, filename="index.m3u8"):
        return video_hls.get_hls(
            Request(self.user),
            self.video_id,
            filename,
        )

    def assert_denied(self, response):
        self.assertEqual(
            response.status, "404 Not Found"
        )

        self.assertNotIn(
            "X-Accel-Redirect",
            dict(response.headers),
        )

    def check_success(self, filename, media_type):
        response = self.get(filename)
        headers = dict(response.headers)

        self.assertEqual(response.status, "200 OK")
        self.assertEqual(response.body, b"")

        self.assertEqual(
            headers["Content-Type"], media_type
        )

        self.assertEqual(
            headers["Cache-Control"],
            "private, no-store",
        )

        self.assertEqual(
            headers["Content-Disposition"],
            "inline",
        )

        self.assertEqual(
            headers["X-Accel-Redirect"],
            "/_protected_hls/"
            + self.storage_name[:32]
            + "/"
            + filename,
        )

        self.access.assert_called_once_with(
            self.user, self.video_id
        )

        self.registry.assert_called_once()

    def test_playlist(self):
        self.check_success(
            "index.m3u8",
            "application/vnd.apple.mpegurl",
        )

    def test_segment(self):
        self.check_success(
            "segment_00000.ts", "video/mp2t"
        )

    def test_anonymous(self):
        with self.assertRaises(PermissionError):
            video_hls.get_hls(
                Request(None),
                self.video_id,
                "index.m3u8",
            )

        self.access.assert_not_called()
        self.registry.assert_not_called()

    def test_inaccessible_video(self):
        self.access.return_value = None
        self.assert_denied(self.get())
        self.registry.assert_not_called()

    def test_unsafe_filenames(self):
        for filename in (
            "../index.m3u8",
            "../../secret",
            "segment_00000.ts/../index.m3u8",
            "segment_abcde.ts",
            "other.m3u8",
        ):
            with self.subTest(filename=filename):
                self.assert_denied(self.get(filename))

        self.access.assert_not_called()
        self.registry.assert_not_called()

    def test_invalid_metadata(self):
        for changes in (
            {"media_type": "video/webm"},
            {"storage_name": "../secret.mp4"},
            {"storage_name": "a" * 32 + ".webm"},
        ):
            with self.subTest(changes=changes):
                self.access.return_value = dict(
                    self.video, **changes
                )
                self.assert_denied(self.get())

    def test_missing_playlist(self):
        (self.folder / "index.m3u8").unlink()
        self.assert_denied(self.get())

    def test_missing_segment(self):
        (self.folder / "segment_00000.ts").unlink()
        self.assert_denied(
            self.get("segment_00000.ts")
        )

    def test_empty_file(self):
        (self.folder / "index.m3u8").write_bytes(b"")
        self.assert_denied(self.get())

    def test_symlink_file(self):
        target = self.root / "outside.m3u8"
        target.write_bytes(b"#EXTM3U")

        path = self.folder / "index.m3u8"
        path.unlink()
        path.symlink_to(target)

        self.assert_denied(self.get())

    def test_symlink_directory(self):
        target = self.root / "outside"
        self.folder.rename(target)
        self.folder.symlink_to(
            target, target_is_directory=True
        )

        self.assert_denied(self.get())


if __name__ == "__main__":
    unittest.main()
