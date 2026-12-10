"""Descriptor-based verified copying without source deletion."""

import hashlib
import os

from .video_storage_atomic import publish_noreplace
from .video_storage_recovery import (
    migration_temp_name,
    lock_copy_directory,
    remove_abandoned_copy,
)
import stat
import uuid

from .video_storage import (
    StorageError,
    normalize_relative_path,
)


CHUNK_SIZE = 1024 * 1024

READ_FLAGS = (
    os.O_RDONLY
    | os.O_NOFOLLOW
    | os.O_NONBLOCK
    | os.O_CLOEXEC
)

WRITE_FLAGS = (
    os.O_WRONLY
    | os.O_CREAT
    | os.O_EXCL
    | os.O_NOFOLLOW
    | os.O_CLOEXEC
)


def validate_name(name):
    normalized = normalize_relative_path(name)

    if not normalized or "/" in normalized:
        raise StorageError("invalid_copy_name")

    return normalized


def identity(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_nlink,
    )


def open_regular(directory_fd, name):
    validate_name(name)

    fd = os.open(
        name,
        READ_FLAGS,
        dir_fd=directory_fd,
    )

    try:
        info = os.fstat(fd)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size <= 0
            or info.st_nlink != 1
        ):
            raise StorageError("invalid_copy_file")

        return fd

    except BaseException:
        os.close(fd)
        raise


def digest_fd(fd):
    before = os.fstat(fd)

    os.lseek(fd, 0, os.SEEK_SET)

    digest = hashlib.sha256()
    total = 0

    while True:
        chunk = os.read(fd, CHUNK_SIZE)

        if not chunk:
            break

        digest.update(chunk)
        total += len(chunk)

    after = os.fstat(fd)

    if (
        identity(before) != identity(after)
        or total != before.st_size
    ):
        raise StorageError("copy_file_changed")

    return total, digest.hexdigest()


def digest_file(directory_fd, name):
    fd = open_regular(directory_fd, name)

    try:
        return digest_fd(fd)
    finally:
        os.close(fd)


def write_all(fd, data):
    view = memoryview(data)

    while view:
        written = os.write(fd, view)

        if written <= 0:
            raise StorageError("copy_write_failed")

        view = view[written:]


def copy_verified(
    source_fd,
    target_fd,
    name,
    expected_size=None,
    expected_sha256=None,
    *,
    item_id=None,
):
    if item_id is None:
        return _copy_verified(
            source_fd, target_fd, name,
            expected_size, expected_sha256,
        )

    with lock_copy_directory(target_fd):
        remove_abandoned_copy(target_fd, item_id)

        return _copy_verified(
            source_fd, target_fd, name,
            expected_size, expected_sha256,
            item_id=item_id,
        )


def _copy_verified(
    source_fd,
    target_fd,
    name,
    expected_size=None,
    expected_sha256=None,
    *,
    item_id=None,
):
    """Copy one file, verify it, and publish without overwrite."""

    validate_name(name)

    source_dir = os.fstat(source_fd)
    target_dir = os.fstat(target_fd)

    if (
        source_dir.st_dev,
        source_dir.st_ino,
    ) == (
        target_dir.st_dev,
        target_dir.st_ino,
    ):
        raise StorageError("copy_same_directory")

    src = open_regular(source_fd, name)

    temp_name = (
        migration_temp_name(item_id)
        if item_id is not None
        else "copy_" + uuid.uuid4().hex + ".tmp"
    )

    temporary_created = False
    out = None

    try:
        before = os.fstat(src)

        if (
            expected_size is not None
            and before.st_size != expected_size
        ):
            raise StorageError("copy_size_mismatch")

        # A verified existing target can be reused
        # during recovery. Never overwrite it.
        try:
            existing = digest_file(
                target_fd, name
            )
        except FileNotFoundError:
            existing = None

        if existing is not None:
            source_digest = digest_fd(src)

            if existing != source_digest:
                raise StorageError(
                    "copy_target_conflict"
                )

            if (
                expected_sha256 is not None
                and source_digest[1]
                    != expected_sha256
            ):
                raise StorageError(
                    "copy_checksum_mismatch"
                )

            return {
                "byte_size": source_digest[0],
                "sha256": source_digest[1],
                "reused": True,
            }

        capacity = os.fstatvfs(target_fd)

        if (
            capacity.f_bavail * capacity.f_frsize
            < before.st_size
        ):
            raise StorageError(
                "copy_insufficient_space"
            )

        out = os.open(
            temp_name,
            WRITE_FLAGS,
            0o640,
            dir_fd=target_fd,
        )

        temporary_created = True

        digest = hashlib.sha256()
        total = 0

        while True:
            chunk = os.read(src, CHUNK_SIZE)

            if not chunk:
                break

            total += len(chunk)

            if total > before.st_size:
                raise StorageError(
                    "copy_source_changed"
                )

            digest.update(chunk)

            write_all(out, chunk)

        if (
            identity(before)
                != identity(os.fstat(src))
            or total != before.st_size
        ):
            raise StorageError(
                "copy_source_changed"
            )

        checksum = digest.hexdigest()

        if (
            expected_sha256 is not None
            and checksum != expected_sha256
        ):
            raise StorageError(
                "copy_checksum_mismatch"
            )

        os.fsync(out)

        os.close(out)
        out = None

        if digest_file(
            target_fd, temp_name
        ) != (total, checksum):
            raise StorageError(
                "copy_verification_failed"
            )

        if digest_fd(src) != (total, checksum):
            raise StorageError(
                "copy_source_changed"
            )

        # Atomic publication without replacing
        # an existing destination file.
        publish_noreplace(
            target_fd, temp_name,
            target_fd, name,
        )

        temporary_created = False

        os.fsync(target_fd)

        if digest_file(
            target_fd, name
        ) != (total, checksum):
            raise StorageError(
                "copy_verification_failed"
            )

        return {
            "byte_size": total,
            "sha256": checksum,
            "reused": False,
        }

    finally:
        try:
            if out is not None:
                os.close(out)

            if temporary_created:
                try:
                    os.unlink(
                        temp_name,
                        dir_fd=target_fd,
                    )
                except FileNotFoundError:
                    pass

                os.fsync(target_fd)
        finally:
            os.close(src)
