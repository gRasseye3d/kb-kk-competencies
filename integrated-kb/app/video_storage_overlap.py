"""Physical and lexical storage directory overlap checks."""

import os

from pathlib import Path

from .video_storage import (
    StorageError,
    DIRECTORY_FLAGS,
)


def location_path(location):
    return Path(location.root.path).joinpath(
        location.relative_path
    )


def directory_key(fd):
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


def ancestor_keys(directory_fd):
    """Return directory identities up to the filesystem root."""

    current = os.open(
        ".",
        DIRECTORY_FLAGS,
        dir_fd=directory_fd,
    )

    keys = set()

    try:
        for _ in range(1024):
            key = directory_key(current)

            if key in keys:
                raise StorageError(
                    "storage_directory_cycle"
                )

            keys.add(key)

            parent = os.open(
                "..",
                DIRECTORY_FLAGS,
                dir_fd=current,
            )

            try:
                parent_key = directory_key(parent)
            except BaseException:
                os.close(parent)
                raise

            if parent_key == key:
                os.close(parent)
                return keys

            os.close(current)
            current = parent

        raise StorageError(
            "storage_directory_depth_exceeded"
        )

    finally:
        os.close(current)


def paths_overlap(first, second):
    first = Path(first)
    second = Path(second)

    return (
        first == second
        or first in second.parents
        or second in first.parents
    )


def directories_overlap(first_fd, second_fd):
    return (
        directory_key(first_fd)
        in ancestor_keys(second_fd)
        or directory_key(second_fd)
        in ancestor_keys(first_fd)
    )


def ensure_distinct_locations(
    first,
    second,
    first_fd,
    second_fd,
):
    if (
        paths_overlap(
            location_path(first),
            location_path(second),
        )
        or directories_overlap(
            first_fd,
            second_fd,
        )
    ):
        raise StorageError(
            "storage_locations_overlap"
        )


def ensure_registry_separation(conn, location, fd):
    """Reject overlaps with any registered storage location."""

    from . import db
    from .video_storage_registry import resolve_location
    from .video_storage_guard import open_verified_location

    if conn is None:
        raise StorageError("transaction_required")

    rows = db.query("""
        SELECT id, kind, root_key, relative_path
        FROM video_storage_locations
        ORDER BY root_key, relative_path
    """, conn=conn)

    for row in rows:
        if (
            row["root_key"] == location.root.key
            and row["relative_path"] == location.relative_path
        ):
            if row["kind"] != location.kind:
                raise StorageError("storage_locations_overlap")

            # Reusing an existing registration is allowed.
            continue

        other = resolve_location(row, row["kind"])

        if paths_overlap(
            location_path(location),
            location_path(other),
        ):
            raise StorageError("storage_locations_overlap")

        # Fail closed if an existing location cannot be
        # inspected safely.
        with open_verified_location(other) as other_fd:
            ensure_distinct_locations(
                location,
                other,
                fd,
                other_fd,
            )
