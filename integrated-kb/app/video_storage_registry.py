"""Trusted storage roots and database location resolution."""

import os
from dataclasses import dataclass
from pathlib import Path

from . import db
from .video_storage import (
    StorageError,
    StorageRoot,
    normalize_relative_path,
    open_storage_directory,
)


@dataclass(frozen=True)
class StorageLocation:
    id: str
    kind: str
    root: StorageRoot
    relative_path: str


def configured_roots():
    """Return deployment-controlled roots only."""

    roots = {
        "legacy_video": StorageRoot(
            "legacy_video",
            "video",
            Path("/srv/kb/uploads/videos"),
            True,
        ),
        "legacy_hls": StorageRoot(
            "legacy_hls",
            "hls",
            Path("/srv/kb/uploads/hls"),
            False,
        ),
    }

    if os.environ.get(
        "KB_MANAGED_VIDEO_STORAGE"
    ) == "1":
        roots["managed_video"] = StorageRoot(
            "managed_video",
            "video",
            Path("/srv/kb/storage/videos"),
            True,
        )

    if os.environ.get(
        "KB_MANAGED_HLS_STORAGE"
    ) == "1":
        roots["managed_hls"] = StorageRoot(
            "managed_hls",
            "hls",
            Path("/srv/kb/storage/hls"),
            True,
        )

    return roots


def resolve_location(row, expected_kind):
    """Resolve a database row against trusted roots."""

    if not row:
        raise StorageError("location_not_found")

    if expected_kind not in ("video", "hls"):
        raise StorageError("invalid_kind")

    if row["kind"] != expected_kind:
        raise StorageError("invalid_kind")

    root = configured_roots().get(row["root_key"])

    if root is None:
        raise StorageError("root_not_configured")

    if root.kind != expected_kind:
        raise StorageError("invalid_kind")

    relative = normalize_relative_path(
        row["relative_path"]
    )

    return StorageLocation(
        str(row["id"]),
        expected_kind,
        root,
        relative,
    )


def get_location(location_id, kind, conn=None):
    row = db.query(
        """
        SELECT id, kind, root_key, relative_path
        FROM video_storage_locations
        WHERE id = %s AND kind = %s
        """,
        (location_id, kind),
        one=True,
        conn=conn,
    )

    return resolve_location(row, kind)


def get_active_location(kind, conn=None):
    if kind not in ("video", "hls"):
        raise StorageError("invalid_kind")

    row = db.query(
        """
        SELECT
            l.id,
            l.kind,
            l.root_key,
            l.relative_path
        FROM video_storage_settings s
        JOIN video_storage_locations l
          ON l.id = s.location_id
         AND l.kind = s.kind
        WHERE s.kind = %s
        """,
        (kind,),
        one=True,
        conn=conn,
    )

    return resolve_location(row, kind)


def directory_identity(location):
    """Return runtime identity for comparison."""

    with open_storage_directory(
        location.root,
        location.relative_path,
        location.kind,
    ) as fd:
        info = os.fstat(fd)

        return {
            "device": info.st_dev,
            "inode": info.st_ino,
        }
