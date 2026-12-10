"""Filesystem fencing and recovery of migration temporary files."""

import fcntl
import os
import stat

from contextlib import contextmanager
from uuid import UUID

from .video_storage import StorageError


def migration_temp_name(item_id):
    try:
        identifier = UUID(str(item_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise StorageError(
            "invalid_migration_item_id"
        ) from exc

    return "copy_" + identifier.hex + ".tmp"


@contextmanager
def lock_copy_directory(directory_fd):
    # Open an independent file description so that
    # flock also excludes another caller in this process.
    fd = os.open(
        ".",
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | os.O_CLOEXEC,
        dir_fd=directory_fd,
    )

    try:
        try:
            fcntl.flock(
                fd,
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )
        except BlockingIOError as exc:
            raise StorageError(
                "migration_directory_busy"
            ) from exc

        yield

    finally:
        os.close(fd)


def remove_abandoned_copy(directory_fd, item_id):
    """Caller must hold the directory copy lock."""

    name = migration_temp_name(item_id)

    try:
        info = os.stat(
            name,
            dir_fd=directory_fd,
            follow_symlinks=False,
        )
    except FileNotFoundError:
        return False

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.geteuid()
    ):
        raise StorageError(
            "unsafe_migration_temp_file"
        )

    os.unlink(name, dir_fd=directory_fd)
    os.fsync(directory_fd)

    return True
