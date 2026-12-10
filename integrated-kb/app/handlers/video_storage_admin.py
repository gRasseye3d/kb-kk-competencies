"""Administrative video storage configuration."""

import os

from .. import access, audit, db
from ..utils import json_response

from ..video_storage import (
    StorageError,
    DIRECTORY_FLAGS,
    COMPONENT_RE,
    normalize_relative_path,
)

from ..video_storage_registry import (
    StorageLocation,
    configured_roots,
    resolve_location,
)

from ..video_storage_guard import (
    open_verified_location,
)

from ..video_storage_io import (
    lock_storage_settings,
)
from ..video_storage_overlap import ensure_registry_separation


def register(router):
    routes = (
        ("GET", "/api/admin/video-storage", settings),
        ("GET", "/api/admin/video-storage/roots", roots),
        (
            "POST",
            "/api/admin/video-storage/directories",
            directories,
        ),
        (
            "POST",
            "/api/admin/video-storage/validate",
            validate,
        ),
        (
            "PUT",
            "/api/admin/video-storage/settings",
            update_settings,
        ),
    )

    for method, path, handler in routes:
        router.route(method, path)(handler)


def require_admin(req):
    if not req.user or "admin" not in req.user["roles"]:
        raise PermissionError("Admin required")

    return req.user


def require_write(req, fields):
    require_admin(req)

    data = access.csrf(req)

    if set(data) != set(fields) | {"csrf"}:
        raise ValueError("Invalid request fields")

    return data


def candidate(data):
    kind = data.get("kind")
    root_key = data.get("root_key")

    if kind not in ("video", "hls"):
        raise StorageError("invalid_kind")

    if not isinstance(root_key, str):
        raise StorageError("invalid_root")

    root = configured_roots().get(root_key)

    if root is None or root.kind != kind:
        raise StorageError("invalid_root")

    relative = normalize_relative_path(
        data.get("relative_path")
    )

    # Legacy locations are fixed.
    if root_key.startswith("legacy_") and relative:
        raise StorageError("invalid_legacy_path")

    return StorageLocation(
        "",
        kind,
        root,
        relative,
    )


def describe(location):
    return {
        "id": location.id,
        "kind": location.kind,
        "root_key": location.root.key,
        "relative_path": location.relative_path,
        "writable_policy": location.root.writable,
    }


def inspect_location(location, write=False):
    result = describe(location)

    try:
        with open_verified_location(
            location,
            write=write,
        ) as fd:

            info = os.fstatvfs(fd)

            result.update({
                "available": True,
                "write_verified": write,
                "total_bytes":
                    info.f_blocks * info.f_frsize,
                "free_bytes":
                    info.f_bavail * info.f_frsize,
            })

    except (StorageError, OSError) as exc:
        result.update({
            "available": False,
            "write_verified": False,
            "error": (
                str(exc)
                if isinstance(exc, StorageError)
                else "storage_unavailable"
            ),
        })

    return result


def settings(req):
    require_admin(req)

    rows = db.query(
        """
        SELECT
            l.id,
            l.kind,
            l.root_key,
            l.relative_path,
            s.revision,
            s.updated_at
        FROM video_storage_settings s
        JOIN video_storage_locations l
          ON l.id = s.location_id
         AND l.kind = s.kind
        ORDER BY s.kind
        """
    )

    result = []

    for row in rows:
        try:
            location = resolve_location(
                row, row["kind"]
            )

            item = inspect_location(location)

        except StorageError as exc:
            item = {
                "id": str(row["id"]),
                "kind": row["kind"],
                "root_key": row["root_key"],
                "relative_path": row["relative_path"],
                "available": False,
                "error": str(exc),
            }

        item["revision"] = row["revision"]
        item["updated_at"] = row["updated_at"]

        result.append(item)

    return json_response({"settings": result})


def roots(req):
    require_admin(req)

    result = []

    for root in configured_roots().values():
        location = StorageLocation(
            "",
            root.kind,
            root,
            "",
        )

        result.append(
            inspect_location(location)
        )

    return json_response({"roots": result})


def directories(req):
    data = require_write(
        req,
        {"kind", "root_key", "relative_path"},
    )

    location = candidate(data)

    result = []

    if location.root.key.startswith("legacy_"):
        with open_verified_location(location):
            pass

        return json_response({
            "location": describe(location),
            "directories": [],
        })

    with open_verified_location(location) as fd:
        for name in os.listdir(fd):

            if COMPONENT_RE.fullmatch(name) is None:
                continue

            child_fd = None

            try:
                child_fd = os.open(
                    name,
                    DIRECTORY_FLAGS,
                    dir_fd=fd,
                )

                if (
                    os.fstat(child_fd).st_dev
                    != os.fstat(fd).st_dev
                ):
                    continue

                result.append(name)

            except OSError:
                continue

            finally:
                if child_fd is not None:
                    os.close(child_fd)

    result.sort(key=str.casefold)

    return json_response({
        "location": describe(location),
        "directories": result,
    })


def validate(req):
    data = require_write(
        req,
        {"kind", "root_key", "relative_path"},
    )

    location = candidate(data)

    return json_response(
        inspect_location(
            location,
            write=location.root.writable,
        )
    )


def update_settings(req):
    data = require_write(
        req,
        {
            "kind",
            "root_key",
            "relative_path",
            "expected_revision",
            "mode",
        },
    )

    if data["mode"] != "keep":
        raise ValueError(
            "Only keep mode is currently supported"
        )

    revision = data["expected_revision"]

    if (
        type(revision) is not int
        or revision < 1
        or revision >= 9223372036854775807
    ):
        raise ValueError("Invalid revision")

    location = candidate(data)

    with db.transaction() as conn:
        lock_storage_settings(
            conn, exclusive=True
        )

        current = db.query(
            """
            SELECT
                s.location_id,
                s.revision,
                l.root_key,
                l.relative_path
            FROM video_storage_settings s
            JOIN video_storage_locations l
              ON l.id = s.location_id
             AND l.kind = s.kind
            WHERE s.kind = %s
            FOR UPDATE OF s
            """,
            (location.kind,),
            one=True,
            conn=conn,
        )

        if not current:
            raise StorageError(
                "settings_not_found"
            )

        if current["revision"] != revision:
            return json_response(
                {"error": "storage_revision_conflict"},
                "409 Conflict",
            )

        active_migration = db.query(
            """
            SELECT id
            FROM video_storage_migrations
            WHERE status IN (
                'pending',
                'copying',
                'verifying',
                'switching'
            )
            LIMIT 1
            """,
            one=True,
            conn=conn,
        )

        if active_migration:
            return json_response(
                {"error": "storage_migration_active"},
                "409 Conflict",
            )

        if (
            current["root_key"] == location.root.key
            and current["relative_path"]
                == location.relative_path
        ):
            return json_response({
                "ok": True,
                "changed": False,
                "revision": revision,
            })

        if not location.root.writable:
            raise StorageError("storage_read_only")

        with open_verified_location(
            location,
            write=True,
        ) as fd:

            ensure_registry_separation(
                conn, location, fd,
            )

            target = db.query(
                """
                INSERT INTO video_storage_locations (
                    kind, root_key, relative_path
                )
                VALUES (%s, %s, %s)
                ON CONFLICT (root_key, relative_path)
                DO UPDATE SET root_key =
                    EXCLUDED.root_key
                RETURNING id, kind
                """,
                (
                    location.kind,
                    location.root.key,
                    location.relative_path,
                ),
                one=True,
                conn=conn,
            )

            if target["kind"] != location.kind:
                raise StorageError("invalid_kind")

            updated = db.query(
                """
                UPDATE video_storage_settings
                SET location_id = %s,
                    revision = revision + 1,
                    updated_at = now()
                WHERE kind = %s
                  AND revision = %s
                RETURNING revision
                """,
                (
                    target["id"],
                    location.kind,
                    revision,
                ),
                one=True,
                conn=conn,
            )

            if not updated:
                raise StorageError(
                    "storage_revision_conflict"
                )

            audit.log(
                req.user["user_id"],
                "video_storage.settings.update",
                "video_storage_location",
                target["id"],
                details={
                    "kind": location.kind,
                    "previous_location_id":
                        str(current["location_id"]),
                    "root_key": location.root.key,
                    "relative_path":
                        location.relative_path,
                    "mode": "keep",
                    "revision": updated["revision"],
                },
                conn=conn,
            )

    return json_response({
        "ok": True,
        "changed": True,
        "location_id": str(target["id"]),
        "revision": updated["revision"],
    })
