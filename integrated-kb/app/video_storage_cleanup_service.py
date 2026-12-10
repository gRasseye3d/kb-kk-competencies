"""Administrative cleanup of completed storage migrations."""

import os
import uuid

from . import db, audit
from . import video_storage_migration as migration

from .video_storage import StorageError
from .video_storage_registry import get_location
from .video_storage_guard import open_verified_location
from .video_storage_overlap import ensure_distinct_locations
from .video_storage_cleanup import remove_verified_source


CLEANUP_BATCH_SIZE = 1
CLEANUP_GRACE_SECONDS = 86400


def ensure_cleanup_allowed(conn, job):
    if job["status"] != "completed":
        raise StorageError("cleanup_migration_not_completed")

    source_id = job["source_location_id"]
    target_id = job["target_location_id"]

    age = db.query("""
        SELECT EXTRACT(
            EPOCH FROM (now() - finished_at)
        ) AS seconds
        FROM video_storage_migrations
        WHERE id = %s
    """, (job["id"],), one=True, conn=conn)

    if (
        not age
        or age["seconds"] is None
        or age["seconds"] < CLEANUP_GRACE_SECONDS
    ):
        raise StorageError("cleanup_grace_period")

    active = db.query("""
        SELECT id FROM video_storage_migrations
        WHERE status IN (
            'pending','copying','verifying','switching'
        )
        LIMIT 1
    """, one=True, conn=conn)

    if active:
        raise StorageError("storage_migration_active")

    setting = db.query("""
        SELECT kind FROM video_storage_settings
        WHERE location_id = %s
        LIMIT 1
    """, (source_id,), one=True, conn=conn)

    if setting:
        raise StorageError("cleanup_source_active")

    reference = db.query("""
        SELECT id FROM video_uploads
        WHERE video_storage_id = %s
           OR hls_storage_id = %s
        LIMIT 1
    """, (source_id, source_id), one=True, conn=conn)

    if reference:
        raise StorageError("cleanup_source_referenced")

    later = db.query("""
        SELECT id FROM video_storage_migrations
        WHERE id <> %s
          AND created_at >= (
              SELECT finished_at
              FROM video_storage_migrations
              WHERE id = %s
          )
          AND (
              source_location_id IN (%s, %s)
              OR target_location_id IN (%s, %s)
          )
        LIMIT 1
    """, (
        job["id"], job["id"],
        source_id, target_id,
        source_id, target_id,
    ), one=True, conn=conn)

    if later:
        raise StorageError("cleanup_location_reused")


def cleanup_item(kind, src, dst, item):
    if item["status"] != "verified":
        raise StorageError("cleanup_item_not_verified")

    parts = migration.split_file_path(
        kind, item["relative_path"],
    )

    args = (
        item["byte_size"],
        item["sha256"],
    )

    if kind == "video":
        return remove_verified_source(
            src, dst, parts[0], *args,
        )

    a = migration.open_child(src, parts[0])

    try:
        b = migration.open_child(dst, parts[0])

        try:
            return remove_verified_source(
                a, b, parts[1], *args,
            )
        finally:
            os.close(b)
    finally:
        os.close(a)


def select_cleanup_item(conn, job_id):
    migration.lock_storage_settings(
        conn, exclusive=True,
    )

    worker = db.query("""
        SELECT pg_try_advisory_xact_lock(
            17017, 2
        ) AS acquired
    """, one=True, conn=conn)

    if not worker or not worker["acquired"]:
        raise StorageError("migration_worker_busy")

    job = migration.get_job(
        job_id, conn, lock=True,
    )

    ensure_cleanup_allowed(conn, job)

    item = db.query("""
        SELECT *
        FROM video_storage_migration_files
        WHERE migration_id = %s
          AND cleanup_status <> 'deleted'
        ORDER BY relative_path
        LIMIT 1 FOR UPDATE
    """, (job_id,), one=True, conn=conn)

    if not item:
        return None

    column = migration.storage_column(job["kind"])

    # Verify that the live video still references
    # the verified destination location.
    video = db.query(f"""
        SELECT {column} AS location_id
        FROM video_uploads
        WHERE id = %s
        FOR UPDATE
    """, (item["video_id"],), one=True, conn=conn)

    if (
        not video
        or str(video["location_id"])
        != str(job["target_location_id"])
    ):
        raise StorageError(
            "cleanup_target_not_referenced"
        )

    source = get_location(
        job["source_location_id"],
        job["kind"],
        conn=conn,
    )

    target = get_location(
        job["target_location_id"],
        job["kind"],
        conn=conn,
    )

    if not source.root.writable:
        raise StorageError("storage_read_only")


    return job, item, source, target


def cleanup_next(job_id, user_id):
    attempt_id = str(uuid.uuid4())

    # Commit the authorization record before touching
    # the filesystem. A later rollback cannot erase it.
    with db.transaction() as conn:
        selected = select_cleanup_item(conn, job_id)

        if not selected:
            return False

        job, item, source, target = selected

        item_id = str(item["id"])

        details = {
            "attempt_id": attempt_id,
            "item_id": item_id,
            "relative_path": item["relative_path"],
            "byte_size": item["byte_size"],
            "sha256": item["sha256"],
        }

        audit.log(
            user_id,
            "video_storage.cleanup.intent",
            "video_storage_migration",
            job["id"],
            details=details,
            conn=conn,
        )

    # Reacquire all locks and recheck safety conditions
    # after the durable intent transaction has committed.
    with db.transaction() as conn:
        selected = select_cleanup_item(conn, job_id)

        if not selected:
            return False

        job, item, source, target = selected

        if (
            str(item["id"]) != item_id
            or item["relative_path"] != details["relative_path"]
            or item["byte_size"] != details["byte_size"]
            or item["sha256"] != details["sha256"]
        ):
            raise StorageError("cleanup_item_changed")

        with open_verified_location(
            source, write=True,
        ) as src:
            with open_verified_location(target) as dst:
                ensure_distinct_locations(
                    source, target, src, dst,
                )

                result = cleanup_item(
                    job["kind"], src, dst, item,
                )

        audit.log(
            user_id,
            "video_storage.cleanup.file",
            "video_storage_migration",
            job["id"],
            details={
                **details,
                "deleted": result["deleted"],
                "already_missing": result["already_missing"],
            },
            conn=conn,
        )

        db.execute("""
            UPDATE video_storage_migration_files
            SET cleanup_status = 'deleted',
                deleted_at = now(),
                error_code = NULL
            WHERE id = %s
        """, (item["id"],), conn=conn)

        return True


def cleanup_batch(job_id, user_id):
    processed = 0

    for _ in range(CLEANUP_BATCH_SIZE):
        if not cleanup_next(job_id, user_id):
            break

        processed += 1

    return {
        "processed": processed,
        "batch_size": CLEANUP_BATCH_SIZE,
    }
