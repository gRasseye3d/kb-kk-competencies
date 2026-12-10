import io
import os
import tempfile
import unittest
import uuid

from pathlib import Path
from unittest.mock import patch

from app.video_storage import (
    StorageError,
    StorageRoot,
)

from app.video_storage_registry import StorageLocation

from app.video_storage_guard import (
    open_verified_location,
    verify_write_access,
)

from app.video_multipart import (
    parse_video_upload,
    VideoUploadError,
)


TOKEN = "a" * 64

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"x" * 64


def request(payload=MP4):
    boundary = "kb-test-boundary"

    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; '
        'name="video"; filename="test.mp4"\r\n'
        "Content-Type: video/mp4\r\n\r\n"
    ).encode() + payload + (
        f"\r\n--{boundary}--\r\n"
    ).encode()

    return {
        "CONTENT_TYPE":
            f"multipart/form-data; boundary={boundary}",
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }


class VideoStorageWriteTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

        self.addCleanup(self.tmp.cleanup)

        self.path = Path(self.tmp.name)

        self.root = StorageRoot(
            "managed_video",
            "video",
            self.path,
            True,
        )

        self.location = StorageLocation(
            str(uuid.uuid4()),
            "video",
            self.root,
            "",
        )

        self.marker = self.path / ".kb-storage-id"

        self.marker.write_text(TOKEN + "\n")

        env = patch.dict(
            os.environ,
            {"KB_STORAGE_ID_MANAGED_VIDEO": TOKEN},
        )

        env.start()
        self.addCleanup(env.stop)

    def test_verified_read(self):
        with open_verified_location(
            self.location
        ) as fd:
            self.assertTrue(os.fstat(fd).st_ino)

    def test_verified_write(self):
        with open_verified_location(
            self.location, write=True
        ) as fd:
            self.assertTrue(os.fstat(fd).st_ino)

        self.assertEqual(
            list(self.path.glob(".kb-probe-*")),
            [],
        )

    def test_missing_marker(self):
        self.marker.unlink()

        with self.assertRaises(StorageError):
            with open_verified_location(self.location):
                pass

    def test_wrong_marker(self):
        self.marker.write_text("b" * 64)

        with self.assertRaises(StorageError):
            with open_verified_location(self.location):
                pass

    def test_missing_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(StorageError):
                with open_verified_location(self.location):
                    pass

    def test_marker_symlink(self):
        self.marker.unlink()

        other = self.path / "other"
        other.write_text(TOKEN)

        self.marker.symlink_to(other)

        with self.assertRaises(StorageError):
            with open_verified_location(self.location):
                pass

    def test_marker_hardlink(self):
        os.link(self.marker, self.path / "other")

        with self.assertRaises(StorageError):
            with open_verified_location(self.location):
                pass

    def test_insufficient_space(self):
        with self.assertRaises(StorageError):
            with open_verified_location(
                self.location,
                write=True,
                required_bytes=10**30,
            ):
                pass

    def test_read_only_policy(self):
        root = StorageRoot(
            "managed_video",
            "video",
            self.path,
            False,
        )

        location = StorageLocation(
            "test", "video", root, ""
        )

        with self.assertRaises(StorageError):
            with open_verified_location(
                location, write=True
            ):
                pass

    def test_missing_directory_not_created(self):
        location = StorageLocation(
            "test", "video", self.root, "missing"
        )

        with self.assertRaises(StorageError):
            with open_verified_location(
                location, write=True
            ):
                pass

        self.assertFalse(
            (self.path / "missing").exists()
        )

    def test_probe_failure(self):
        with open_verified_location(
            self.location
        ) as fd:
            with patch(
                "app.video_storage_guard.os.open",
                side_effect=PermissionError,
            ):
                with self.assertRaises(StorageError):
                    verify_write_access(fd)

    def test_upload_to_selected_directory(self):
        with open_verified_location(
            self.location, write=True
        ) as fd:

            result = parse_video_upload(
                request(),
                directory_fd=fd,
            )

            path = self.path / result["temp_name"]

            self.assertEqual(path.read_bytes(), MP4)

            self.assertEqual(
                result["byte_size"], len(MP4)
            )

            path.unlink()

    def test_invalid_upload_cleanup(self):
        with open_verified_location(
            self.location, write=True
        ) as fd:

            with self.assertRaises(VideoUploadError):
                parse_video_upload(
                    request(b"not-a-video"),
                    directory_fd=fd,
                )

        self.assertEqual(
            list(self.path.glob("*.upload")),
            [],
        )

    def test_existing_temp_file_preserved(self):
        video_id = uuid.uuid4()

        existing = (
            self.path / f".{video_id.hex}.upload"
        )

        existing.write_bytes(b"existing-data")

        with open_verified_location(
            self.location, write=True
        ) as fd:

            with patch(
                "app.video_multipart.uuid.uuid4",
                return_value=video_id,
            ):
                with self.assertRaises(FileExistsError):
                    parse_video_upload(
                        request(),
                        directory_fd=fd,
                    )

        self.assertEqual(
            existing.read_bytes(),
            b"existing-data",
        )

    def test_nested_directory_upload(self):
        nested = self.path / "archive"
        nested.mkdir()

        location = StorageLocation(
            "test", "video", self.root, "archive"
        )

        with open_verified_location(
            location, write=True
        ) as fd:

            result = parse_video_upload(
                request(),
                directory_fd=fd,
            )

            self.assertEqual(
                (nested / result["temp_name"]).read_bytes(),
                MP4,
            )

    def test_symlink_directory_rejected(self):
        nested = self.path / "archive"
        nested.symlink_to(self.path)

        location = StorageLocation(
            "test", "video", self.root, "archive"
        )

        with self.assertRaises(StorageError):
            with open_verified_location(
                location, write=True
            ):
                pass


if __name__ == "__main__":
    unittest.main()
