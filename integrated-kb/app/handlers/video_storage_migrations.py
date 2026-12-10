"""Administrative API for video storage migration jobs."""

from uuid import UUID

from .. import db, audit, access
from ..utils import json_response
from ..video_storage import StorageError
from ..video_storage_registry import resolve_location
from ..video_storage_guard import open_verified_location
from .. import video_storage_migration as migration
from ..video_storage_overlap import ensure_registry_separation


def response(data, status="200 OK"):
    return json_response(
        data, status,
        headers=[("Cache-Control", "no-store")],
    )


def denied():
    return response(
        {"error": "forbidden"}, "403 Forbidden",
    )


def conflict(code):
    return response(
        {"error": code}, "409 Conflict",
    )


def invalid():
    return response(
        {"error": "invalid_request"}, "400 Bad Request",
    )


def is_admin(req):
    user = req.user
    return bool(user and "admin" in user.get("roles", []))


def valid_uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def list_jobs(req):
    if not is_admin(req):
        return denied()

    jobs = db.query("""
        SELECT
            m.*,
            s.root_key AS source_root,
            s.relative_path AS source_path,
            t.root_key AS target_root,
            t.relative_path AS target_path,
            COALESCE(c.deleted_files, 0)
                AS cleanup_deleted_files,
            COALESCE(c.retained_files, 0)
                AS cleanup_retained_files,
            COALESCE(c.deleted_bytes, 0)
                AS cleanup_deleted_bytes
        FROM video_storage_migrations m
        LEFT JOIN LATERAL (
            SELECT
                count(*) FILTER (
                    WHERE f.cleanup_status = 'deleted'
                ) AS deleted_files,
                count(*) FILTER (
                    WHERE f.cleanup_status <> 'deleted'
                ) AS retained_files,
                sum(f.byte_size) FILTER (
                    WHERE f.cleanup_status = 'deleted'
                ) AS deleted_bytes
            FROM video_storage_migration_files f
            WHERE f.migration_id = m.id
        ) c ON TRUE
        JOIN video_storage_locations s
            ON s.id = m.source_location_id
        JOIN video_storage_locations t
            ON t.id = m.target_location_id
        ORDER BY m.created_at DESC, m.id DESC
        LIMIT 100
    """)

    return response({"jobs": jobs})


def get_job(req, job_id):
    if not is_admin(req):
        return denied()

    job_id = valid_uuid(job_id)
    if not job_id:
        return invalid()

    try:
        job = migration.get_job(job_id)
    except StorageError:
        return response(
            {"error": "migration_not_found"},
            "404 Not Found",
        )

    return response({"job": job})


def create_job(req):
    if not is_admin(req):
        return denied()

    data = access.csrf(req)

    if not isinstance(data, dict):
        return invalid()

    fields = {
        "kind", "root_key", "relative_path",
        "expected_revision", "csrf",
    }

    if set(data) - fields:
        return invalid()

    kind = data.get("kind")
    root_key = data.get("root_key")
    path = data.get("relative_path")
    revision = data.get("expected_revision")

    if (
        kind not in ("video", "hls")
        or not isinstance(root_key, str)
        or not isinstance(path, str)
        or type(revision) is not int
        or not 1 <= revision < 9223372036854775807
    ):
        return invalid()

    try:
        with db.transaction() as conn:
            migration.lock_storage_settings(
                conn, exclusive=True,
            )

            current = db.query("""
                SELECT location_id, revision
                FROM video_storage_settings
                WHERE kind = %s FOR UPDATE
            """, (kind,), one=True, conn=conn)

            if not current or current["revision"] != revision:
                raise StorageError("storage_revision_conflict")

            target = resolve_location({
                "id": None,
                "kind": kind,
                "root_key": root_key,
                "relative_path": path,
            }, kind)

            if (
                target.root.key.startswith("legacy_")
                and target.relative_path
            ):
                raise StorageError("invalid_legacy_path")

            with open_verified_location(
                target, write=True,
            ) as fd:
                ensure_registry_separation(
                    conn, target, fd,
                )

            row = db.query("""
                INSERT INTO video_storage_locations
                    (kind, root_key, relative_path)
                VALUES (%s, %s, %s)
                ON CONFLICT (root_key, relative_path)
                DO UPDATE SET root_key = EXCLUDED.root_key
                RETURNING id, kind
            """, (
                kind, root_key, target.relative_path,
            ), one=True, conn=conn)

            if row["kind"] != kind:
                raise StorageError("invalid_kind")

            job = migration.create_job(
                conn,
                kind,
                current["location_id"],
                row["id"],
                req.user["user_id"],
            )

    except StorageError as exc:
        return conflict(str(exc))

    except OSError:
        return conflict("filesystem_error")

    return response({"job": job}, "201 Created")


def change_status(req, job_id, operation):
    if not is_admin(req):
        return denied()

    data = access.csrf(req)

    if not isinstance(data, dict) or set(data) - {"csrf"}:
        return invalid()

    job_id = valid_uuid(job_id)

    if not job_id:
        return invalid()

    try:
        with db.transaction() as conn:
            migration.lock_storage_settings(
                conn, exclusive=True,
            )

            job = migration.get_job(
                job_id, conn, lock=True,
            )

            if operation == "cancel":
                if job["status"] not in migration.ACTIVE:
                    raise StorageError(
                        "migration_not_active"
                    )

                db.execute("""
                    UPDATE video_storage_migrations
                    SET status = 'cancelled',
                        updated_at = now(),
                        finished_at = now()
                    WHERE id = %s
                """, (job_id,), conn=conn)

            elif operation == "retry":

                worker_lock = db.query(
                    """
                    SELECT pg_try_advisory_xact_lock(
                        17017, 2
                    ) AS acquired
                    """,
                    one=True,
                    conn=conn,
                )

                if not worker_lock["acquired"]:
                    raise StorageError(
                        "migration_worker_busy"
                    )

                if job["status"] not in (
                    "failed", "cancelled",
                ):
                    raise StorageError(
                        "migration_not_retryable"
                    )

                active = db.query("""
                    SELECT id
                    FROM video_storage_migrations
                    WHERE status IN (
                        'pending', 'copying',
                        'verifying', 'switching'
                    )
                    LIMIT 1
                """, one=True, conn=conn)

                if active:
                    raise StorageError(
                        "storage_migration_active"
                    )

                current = db.query("""
                    SELECT location_id
                    FROM video_storage_settings
                    WHERE kind = %s FOR UPDATE
                """, (job["kind"],), one=True, conn=conn)

                if (
                    not current
                    or str(current["location_id"])
                    != str(job["source_location_id"])
                ):
                    raise StorageError(
                        "migration_source_changed"
                    )

                db.execute("""
                    UPDATE video_storage_migrations
                    SET status = 'pending',
                        error_code = NULL,
                        finished_at = NULL,
                        updated_at = now()
                    WHERE id = %s
                """, (job_id,), conn=conn)

            else:
                return invalid()

            audit.log(
                req.user["user_id"],
                "video_storage.migration." + operation,
                "video_storage_migration",
                job_id,
                details={},
                conn=conn,
            )

            result = migration.get_job(job_id, conn)

    except StorageError as exc:
        return conflict(str(exc))

    return response({"job": result})


def cancel_job(req, job_id):
    return change_status(req, job_id, "cancel")


def retry_job(req, job_id):
    return change_status(req, job_id, "retry")


def cleanup_job(req, job_id):
    if not is_admin(req):
        return denied()

    job_id = valid_uuid(job_id)

    if not job_id:
        return invalid()

    data = access.csrf(req)

    if not isinstance(data, dict):
        return invalid()

    if set(data) - {"csrf", "confirmation"}:
        return invalid()

    if data.get("confirmation") != "DELETE_OLD_COPIES":
        return invalid()

    from ..video_storage_cleanup_service import cleanup_batch

    try:
        result = cleanup_batch(
            job_id,
            req.user["user_id"],
        )
    except StorageError as exc:
        return conflict(str(exc))
    except OSError:
        return conflict("filesystem_error")

    return response({
        "ok": True,
        **result,
    })


def register(router):
    base = "/api/admin/video-storage/migrations"

    router.route("GET", base)(list_jobs)
    router.route("POST", base)(create_job)

    router.route(
        "GET", base + "/<job_id>",
    )(get_job)

    router.route(
        "POST", base + "/<job_id>/cancel",
    )(cancel_job)

    router.route(
        "POST", base + "/<job_id>/retry",
    )(retry_job)

    router.route(
        "POST", base + "/<job_id>/cleanup",
    )(cleanup_job)
