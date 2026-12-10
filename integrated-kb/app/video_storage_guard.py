"""Runtime checks for deployment-controlled video storage."""

import hmac
import os
import re
import stat
import uuid

from contextlib import contextmanager

from .video_storage import (
    StorageError,
    open_storage_directory,
)


MARKER_NAME = ".kb-storage-id"

TOKEN_RE = re.compile(r"^[a-f0-9]{64}$")


def expected_marker(root):
    key = f"KB_STORAGE_ID_{root.key.upper()}"

    token = os.environ.get(key, "")

    if not TOKEN_RE.fullmatch(token):
        raise StorageError("storage_identity_not_configured")

    return token


def verify_root_marker(root, fd):
    expected = expected_marker(root)

    marker_fd = None

    try:
        marker_fd = os.open(
            MARKER_NAME,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | os.O_NONBLOCK
            | os.O_CLOEXEC,
            dir_fd=fd,
        )

        info = os.fstat(marker_fd)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_size not in (64, 65)
        ):
            raise StorageError("invalid_storage_marker")

        actual = os.read(marker_fd, 66).decode(
            "ascii"
        ).rstrip("\n")

        if not hmac.compare_digest(actual, expected):
            raise StorageError("storage_identity_mismatch")

    except (OSError, UnicodeError) as exc:
        raise StorageError(
            "storage_identity_unavailable"
        ) from exc

    finally:
        if marker_fd is not None:
            os.close(marker_fd)


def verify_write_access(fd):
    name = f".kb-probe-{uuid.uuid4().hex}"

    probe_fd = None
    created = False

    try:
        probe_fd = os.open(
            name,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | os.O_NOFOLLOW
            | os.O_CLOEXEC,
            0o600,
            dir_fd=fd,
        )

        created = True

        if os.write(probe_fd, b"kb-storage") != 10:
            raise StorageError("storage_write_incomplete")

        os.fsync(probe_fd)

    except OSError as exc:
        raise StorageError("storage_not_writable") from exc

    finally:
        if probe_fd is not None:
            os.close(probe_fd)

        if created:
            try:
                os.unlink(name, dir_fd=fd)
            except OSError as exc:
                raise StorageError(
                    "storage_probe_cleanup_failed"
                ) from exc


@contextmanager
def open_verified_location(
    location,
    *,
    write=False,
    required_bytes=0,
):
    root = location.root

    if write and not root.writable:
        raise StorageError("storage_read_only")

    if (
        type(required_bytes) is not int
        or required_bytes < 0
    ):
        raise StorageError("invalid_required_bytes")

    with open_storage_directory(
        root, "", location.kind
    ) as root_fd:

        # Managed roots must have a provisioned identity.
        # Legacy roots remain compatible during transition.
        if root.key.startswith("managed_"):
            verify_root_marker(root, root_fd)

        root_info = os.fstat(root_fd)

        with open_storage_directory(
            root,
            location.relative_path,
            location.kind,
        ) as fd:

            info = os.fstat(fd)

            if info.st_dev != root_info.st_dev:
                raise StorageError(
                    "unexpected_storage_device"
                )

            with open_storage_directory(
                root, "", location.kind
            ) as current_root_fd:

                current = os.fstat(current_root_fd)

                if (
                    current.st_dev,
                    current.st_ino,
                ) != (
                    root_info.st_dev,
                    root_info.st_ino,
                ):
                    raise StorageError(
                        "storage_identity_changed"
                    )

            if write:
                capacity = os.fstatvfs(fd)

                if capacity.f_flag & getattr(
                    os, "ST_RDONLY", 1
                ):
                    raise StorageError("storage_read_only")

                free_bytes = (
                    capacity.f_bavail
                    * capacity.f_frsize
                )

                if free_bytes < required_bytes:
                    raise StorageError(
                        "insufficient_storage_space"
                    )

                verify_write_access(fd)

            yield fd
