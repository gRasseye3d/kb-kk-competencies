"""Verified removal of obsolete migration source files."""

import os

from .video_storage import StorageError

from .video_storage_copy import (
    digest_fd,
    identity,
    open_regular,
    validate_name,
)

from .video_storage_overlap import directories_overlap
from .video_storage_recovery import lock_copy_directory


def remove_verified_source(
    source_fd,
    target_fd,
    name,
    expected_size,
    expected_sha256,
):
    """Remove only a verified obsolete source file.

    The caller must establish that the source location
    is no longer referenced and cleanup is authorized.
    """

    validate_name(name)

    if (
        type(expected_size) is not int
        or expected_size <= 0
        or not isinstance(expected_sha256, str)
        or len(expected_sha256) != 64
        or any(
            char not in "0123456789abcdef"
            for char in expected_sha256
        )
    ):
        raise StorageError("invalid_cleanup_metadata")

    if directories_overlap(source_fd, target_fd):
        raise StorageError("storage_locations_overlap")

    expected = (expected_size, expected_sha256)

    # Nonblocking locks prevent conflicting migration
    # workers from operating on either directory.
    with lock_copy_directory(source_fd):
        with lock_copy_directory(target_fd):

            target = open_regular(target_fd, name)

            try:
                target_info = os.fstat(target)

                if digest_fd(target) != expected:
                    raise StorageError(
                        "cleanup_target_verification_failed"
                    )

                # Ensure the verified target is durable
                # before removing the source copy.
                os.fsync(target)
                os.fsync(target_fd)

                try:
                    source = open_regular(
                        source_fd, name,
                    )
                except FileNotFoundError:
                    os.fsync(source_fd)

                    return {
                        "deleted": False,
                        "already_missing": True,
                    }

                try:
                    source_info = os.fstat(source)

                    if digest_fd(source) != expected:
                        raise StorageError(
                            "cleanup_source_verification_failed"
                        )

                    current_target = os.stat(
                        name,
                        dir_fd=target_fd,
                        follow_symlinks=False,
                    )

                    if (
                        identity(current_target)
                        != identity(target_info)
                    ):
                        raise StorageError(
                            "cleanup_target_changed"
                        )

                    current_source = os.stat(
                        name,
                        dir_fd=source_fd,
                        follow_symlinks=False,
                    )

                    if (
                        identity(current_source)
                        != identity(source_info)
                    ):
                        raise StorageError(
                            "cleanup_source_changed"
                        )

                    os.unlink(
                        name,
                        dir_fd=source_fd,
                    )

                    os.fsync(source_fd)

                    return {
                        "deleted": True,
                        "already_missing": False,
                    }

                finally:
                    os.close(source)

            finally:
                os.close(target)
