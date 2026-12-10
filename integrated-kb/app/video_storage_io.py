"""Storage-aware video delivery and upload registration."""

import os

from .video_storage_atomic import publish_noreplace
import re
import stat
import uuid

from . import db
from .video_storage import StorageError, DIRECTORY_FLAGS
from .video_storage_guard import open_verified_location
from .video_storage_registry import (
    get_active_location,
    get_location,
)
from .video_multipart import parse_video_upload
from .video_hls import (
    validate_storage_name,
    validate_hls_filename,
)


ROUTES = {
    "legacy_video": "/_protected_videos/",
    "legacy_hls": "/_protected_hls/",
    "managed_video": "/_protected_managed_videos/",
    "managed_hls": "/_protected_managed_hls/",
}

FILE_FLAGS = (
    os.O_RDONLY
    | os.O_NOFOLLOW
    | os.O_NONBLOCK
    | os.O_CLOEXEC
)

VIDEO_NAME_RE = re.compile(
    r"^[0-9a-f]{32}\.(mp4|webm)$"
)


def lock_storage_settings(conn, exclusive=False):
    """All storage writers and migrations use the same lock."""

    function = (
        "pg_advisory_xact_lock"
        if exclusive
        else "pg_advisory_xact_lock_shared"
    )

    db.query(
        f"SELECT {function}(%s, %s)",
        (17017, 1),
        conn=conn,
    )


def protected_uri(location, *parts):
    prefix = ROUTES.get(location.root.key)

    if prefix is None:
        raise StorageError("invalid_storage_route")

    components = []

    if location.relative_path:
        components.extend(
            location.relative_path.split("/")
        )

    components.extend(parts)

    from .video_storage import normalize_relative_path

    relative = normalize_relative_path(
        "/".join(components)
    )

    if not relative:
        raise StorageError("invalid_storage_route")

    return prefix + relative


def validate_file(fd, name, expected_size=None):
    file_fd = os.open(
        name,
        FILE_FLAGS,
        dir_fd=fd,
    )

    try:
        info = os.fstat(file_fd)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size <= 0
            or info.st_nlink != 1
        ):
            raise StorageError("invalid_storage_file")

        if (
            expected_size is not None
            and info.st_size != expected_size
        ):
            raise StorageError("invalid_storage_size")

    finally:
        os.close(file_fd)


def original_uri(video):
    name = video["storage_name"]

    if (
        not isinstance(name, str)
        or not VIDEO_NAME_RE.fullmatch(name)
    ):
        raise StorageError("invalid_video_name")

    expected = {
        "video/mp4": ".mp4",
        "video/webm": ".webm",
    }.get(video["media_type"])

    if not expected or not name.endswith(expected):
        raise StorageError("invalid_video_type")

    location = get_location(
        video["video_storage_id"],
        "video",
    )

    with open_verified_location(location) as fd:
        validate_file(
            fd,
            name,
            video["byte_size"],
        )

    return protected_uri(location, name)


def hls_uri(video, filename):
    name = video["storage_name"]

    if (
        video["media_type"] != "video/mp4"
        or not validate_storage_name(name)
        or not validate_hls_filename(filename)
    ):
        raise StorageError("invalid_hls_name")

    location = get_location(
        video["hls_storage_id"],
        "hls",
    )

    with open_verified_location(location) as fd:
        video_fd = os.open(
            name[:32],
            DIRECTORY_FLAGS,
            dir_fd=fd,
        )

        try:
            validate_file(video_fd, filename)
        finally:
            os.close(video_fd)

    return protected_uri(
        location,
        name[:32],
        filename,
    )


def register_upload(environ, user_id, content_length):
    """Keep the directory open until database commit."""

    from contextlib import ExitStack

    upload = None
    final_name = None
    published = False
    fd = None
    commit_pending = False

    with ExitStack() as stack:
        try:
            with db.transaction() as conn:
                lock_storage_settings(conn)

                video_location = get_active_location(
                    "video", conn=conn
                )

                hls_location = get_active_location(
                    "hls", conn=conn
                )

                fd = stack.enter_context(
                    open_verified_location(
                        video_location,
                        write=True,
                        required_bytes=content_length,
                    )
                )

                upload = parse_video_upload(
                    environ,
                    directory_fd=fd,
                )

                extension = {
                    "video/mp4": ".mp4",
                    "video/webm": ".webm",
                }[upload["media_type"]]

                final_name = uuid.uuid4().hex + extension

                publish_noreplace(
                    fd, upload["temp_name"],
                    fd, final_name,
                )

                published = True

                validate_file(
                    fd,
                    final_name,
                    upload["byte_size"],
                )

                os.fsync(fd)

                db.execute(
                    """
                    INSERT INTO video_uploads (
                        id,
                        uploaded_by,
                        page_id,
                        filename,
                        storage_name,
                        media_type,
                        byte_size,
                        video_storage_id,
                        hls_storage_id
                    )
                    VALUES (
                        %s, %s, NULL, %s, %s,
                        %s, %s, %s, %s
                    )
                    """,
                    (
                        upload["id"],
                        user_id,
                        upload["filename"],
                        final_name,
                        upload["media_type"],
                        upload["byte_size"],
                        video_location.id,
                        hls_location.id,
                    ),
                    conn=conn,
                )

                commit_pending = True

        except BaseException:
            if fd is not None and upload is not None:

                # A failed commit may have an unknown outcome.
                # Preserve the final file in that case.
                if published and not commit_pending:
                    try:
                        os.unlink(final_name, dir_fd=fd)
                    except FileNotFoundError:
                        pass

                try:
                    os.unlink(
                        upload["temp_name"],
                        dir_fd=fd,
                    )
                except FileNotFoundError:
                    pass

                os.fsync(fd)

            raise

    return upload
