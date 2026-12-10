"""Validation of local MPEG-TS HLS media playlists."""

import os
import stat

from .video_storage import StorageError
from .video_hls import SEGMENT_NAME_RE


MAX_PLAYLIST_BYTES = 4 * 1024 * 1024

ALLOWED_TAGS = {
    "#EXTM3U",
    "#EXTINF",
    "#EXT-X-VERSION",
    "#EXT-X-TARGETDURATION",
    "#EXT-X-MEDIA-SEQUENCE",
    "#EXT-X-DISCONTINUITY-SEQUENCE",
    "#EXT-X-DISCONTINUITY",
    "#EXT-X-ENDLIST",
    "#EXT-X-PLAYLIST-TYPE",
    "#EXT-X-INDEPENDENT-SEGMENTS",
    "#EXT-X-PROGRAM-DATE-TIME",
    "#EXT-X-BYTERANGE",
    "#EXT-X-START",
}


def validate_playlist(content, names):
    if not isinstance(content, bytes):
        raise StorageError("invalid_hls_playlist")

    if not content or len(content) > MAX_PLAYLIST_BYTES:
        raise StorageError("invalid_hls_playlist_size")

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StorageError(
            "invalid_hls_playlist_encoding"
        ) from exc

    if any(
        ord(char) < 32 and char not in "\r\n\t"
        for char in text
    ):
        raise StorageError("invalid_hls_playlist")

    lines = text.splitlines()

    if not lines or lines[0] != "#EXTM3U":
        raise StorageError("invalid_hls_playlist_header")

    references = set()

    for line in lines[1:]:
        if not line:
            continue

        if line != line.strip():
            raise StorageError("invalid_hls_playlist_line")

        if line.startswith("#"):
            if line.startswith("#EXT"):
                tag = line.split(":", 1)[0]

                if tag not in ALLOWED_TAGS:
                    raise StorageError(
                        "unsupported_hls_playlist_tag"
                    )

                if "URI=" in line.upper():
                    raise StorageError(
                        "invalid_hls_playlist_uri"
                    )

            continue

        if not SEGMENT_NAME_RE.fullmatch(line):
            raise StorageError("invalid_hls_playlist_uri")

        references.add(line)

    segments = {
        name for name in names
        if SEGMENT_NAME_RE.fullmatch(name)
    }

    if not references:
        raise StorageError("migration_hls_segments_missing")

    if references != segments:
        raise StorageError(
            "migration_hls_playlist_mismatch"
        )

    return references


def verify_playlist(directory_fd, names):
    flags = (
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
        | os.O_CLOEXEC
    )

    fd = os.open(
        "index.m3u8",
        flags,
        dir_fd=directory_fd,
    )

    try:
        before = os.fstat(fd)

        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_size <= 0
            or before.st_size > MAX_PLAYLIST_BYTES
        ):
            raise StorageError("invalid_hls_playlist_file")

        content = bytearray()

        while len(content) <= MAX_PLAYLIST_BYTES:
            chunk = os.read(fd, 65536)

            if not chunk:
                break

            content.extend(chunk)

        after = os.fstat(fd)

        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ctime_ns != after.st_ctime_ns
            or before.st_nlink != after.st_nlink
            or len(content) != before.st_size
        ):
            raise StorageError("hls_playlist_changed")

        return validate_playlist(bytes(content), names)

    finally:
        os.close(fd)
