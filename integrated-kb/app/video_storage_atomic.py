"""Atomic file publication without replacing existing files."""

import ctypes
import os
import re

from .video_storage import (
    StorageError,
    normalize_relative_path,
)


RENAME_NOREPLACE = 1

LIBC = ctypes.CDLL(None, use_errno=True)

RENAMEAT2 = getattr(LIBC, "renameat2", None)

if RENAMEAT2 is not None:
    RENAMEAT2.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    RENAMEAT2.restype = ctypes.c_int


def validate_name(name):
    if isinstance(name, str) and re.fullmatch(
        r"\.[0-9a-f]{32}\.upload", name
    ):
        return name

    name = normalize_relative_path(name)

    if not name or "/" in name:
        raise StorageError("invalid_publication_name")

    return name


def publish_noreplace(
    source_fd,
    source_name,
    target_fd,
    target_name,
):
    """Publish a file atomically, never overwrite a target."""

    source_name = validate_name(source_name)
    target_name = validate_name(target_name)

    if RENAMEAT2 is None:
        raise StorageError(
            "atomic_publication_unavailable"
        )

    result = RENAMEAT2(
        source_fd,
        os.fsencode(source_name),
        target_fd,
        os.fsencode(target_name),
        RENAME_NOREPLACE,
    )

    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
