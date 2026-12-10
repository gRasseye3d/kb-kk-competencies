import os
import tempfile
import unittest

from pathlib import Path

from app.video_storage import StorageError
from app.video_storage_playlist import (
    MAX_PLAYLIST_BYTES,
    validate_playlist,
    verify_playlist,
)


SEGMENT = "segment_00001.ts"
NAMES = ["index.m3u8", SEGMENT]

VALID = (
    b"#EXTM3U\n"
    b"#EXT-X-VERSION:3\n"
    b"#EXT-X-TARGETDURATION:10\n"
    b"#EXTINF:10.0,\n"
    b"segment_00001.ts\n"
    b"#EXT-X-ENDLIST\n"
)


class PlaylistTests(unittest.TestCase):

    def test_valid_playlist(self):
        self.assertEqual(
            validate_playlist(VALID, NAMES),
            {SEGMENT},
        )

    def test_windows_line_endings(self):
        validate_playlist(
            VALID.replace(b"\n", b"\r\n"), NAMES,
        )

    def test_invalid_header(self):
        with self.assertRaises(StorageError):
            validate_playlist(b"invalid", NAMES)

    def test_invalid_encoding(self):
        with self.assertRaises(StorageError):
            validate_playlist(b"#EXTM3U\n\xff", NAMES)

    def test_empty_playlist(self):
        with self.assertRaises(StorageError):
            validate_playlist(b"", NAMES)

    def test_no_segments(self):
        with self.assertRaises(StorageError):
            validate_playlist(b"#EXTM3U\n", NAMES)

    def test_missing_segment(self):
        with self.assertRaises(StorageError):
            validate_playlist(VALID, ["index.m3u8"])

    def test_extra_segment(self):
        with self.assertRaises(StorageError):
            validate_playlist(
                VALID, NAMES + ["segment_00002.ts"],
            )

    def test_unsafe_references(self):
        for reference in (
            b"../segment_00001.ts",
            b"/segment_00001.ts",
            b"https://example.com/video.ts",
            b"//example.com/video.ts",
            b"segment_00001.ts?token=1",
            b"segment_00001.ts#fragment",
            b"%2e%2e/segment_00001.ts",
            b"other.m3u8",
            b"segment_00001.ts\x00",
        ):
            with self.subTest(reference=reference):
                with self.assertRaises(StorageError):
                    validate_playlist(
                        b"#EXTM3U\n" + reference,
                        NAMES,
                    )

    def test_external_key(self):
        content = VALID.replace(
            b"#EXTINF",
            b'#EXT-X-KEY:METHOD=AES-128,URI="https://example.com/key"\n'
            b"#EXTINF",
        )

        with self.assertRaises(StorageError):
            validate_playlist(content, NAMES)

    def test_master_playlist(self):
        content = (
            b"#EXTM3U\n"
            b"#EXT-X-STREAM-INF:BANDWIDTH=1000\n"
            b"other.m3u8\n"
        )

        with self.assertRaises(StorageError):
            validate_playlist(content, NAMES)

    def test_oversized_playlist(self):
        with self.assertRaises(StorageError):
            validate_playlist(
                b"x" * (MAX_PLAYLIST_BYTES + 1),
                NAMES,
            )

    def test_real_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "index.m3u8").write_bytes(VALID)

            fd = os.open(
                path, os.O_RDONLY | os.O_DIRECTORY,
            )

            try:
                self.assertEqual(
                    verify_playlist(fd, NAMES),
                    {SEGMENT},
                )
            finally:
                os.close(fd)

    def test_symlink_playlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "real.m3u8").write_bytes(VALID)
            (path / "index.m3u8").symlink_to(
                path / "real.m3u8"
            )

            fd = os.open(
                path, os.O_RDONLY | os.O_DIRECTORY,
            )

            try:
                with self.assertRaises(
                    (StorageError, OSError)
                ):
                    verify_playlist(fd, NAMES)
            finally:
                os.close(fd)


if __name__ == "__main__":
    unittest.main()
