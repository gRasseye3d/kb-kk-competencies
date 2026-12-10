"""Persistent video storage migration service."""

import os
import stat
from contextlib import contextmanager

from . import db, audit
from .video_storage import (
    StorageError, DIRECTORY_FLAGS, normalize_relative_path,
)
from .video_storage_registry import get_location
from .video_storage_guard import open_verified_location
from .video_storage_io import VIDEO_NAME_RE, lock_storage_settings
from .video_hls import validate_storage_name, validate_hls_filename
from .video_storage_copy import copy_verified, digest_file
from .video_storage_playlist import verify_playlist
from .video_storage_overlap import ensure_distinct_locations

ACTIVE = ("pending", "copying", "verifying", "switching")
COLUMNS = {"video": "video_storage_id", "hls": "hls_storage_id"}


@contextmanager
def migration_transaction(conn=None):
    if conn is None:
        with db.transaction() as own:
            yield own
        return

    if conn.closed or conn.autocommit:
        raise StorageError("migration_connection_invalid")

    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def storage_column(kind):
    if kind not in COLUMNS:
        raise StorageError("invalid_kind")
    return COLUMNS[kind]


def get_job(job_id, conn=None, lock=False):
    if lock and conn is None:
        raise StorageError("transaction_required")
    sql = "SELECT * FROM video_storage_migrations WHERE id = %s"
    if lock:
        sql += " FOR UPDATE"
    row = db.query(sql, (job_id,), one=True, conn=conn)
    if not row:
        raise StorageError("migration_not_found")
    return row


def create_job(conn, kind, source_id, target_id, user_id):
    storage_column(kind)
    if conn is None:
        raise StorageError("transaction_required")
    if str(source_id) == str(target_id):
        raise StorageError("migration_same_location")

    lock_storage_settings(conn, exclusive=True)

    active = db.query("""
        SELECT id FROM video_storage_migrations
        WHERE status IN ('pending','copying','verifying','switching')
        LIMIT 1
    """, one=True, conn=conn)

    if active:
        raise StorageError("storage_migration_active")

    current = db.query("""
        SELECT location_id FROM video_storage_settings
        WHERE kind = %s FOR UPDATE
    """, (kind,), one=True, conn=conn)

    if not current or str(current["location_id"]) != str(source_id):
        raise StorageError("migration_source_changed")

    source = get_location(source_id, kind, conn=conn)
    target = get_location(target_id, kind, conn=conn)

    if not target.root.writable:
        raise StorageError("storage_read_only")

    with open_verified_location(source) as src:
        with open_verified_location(target, write=True) as dst:
            ensure_distinct_locations(
                source, target, src, dst,
            )

    job = db.query("""
        INSERT INTO video_storage_migrations
            (kind, source_location_id, target_location_id, requested_by)
        VALUES (%s,%s,%s,%s)
        RETURNING *
    """, (kind, source_id, target_id, user_id),
        one=True, conn=conn)

    audit.log(
        user_id, "video_storage.migration.create",
        "video_storage_migration", job["id"],
        details={"kind": kind}, conn=conn,
    )
    return job


def file_size(fd, name):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_size <= 0
    ):
        raise StorageError("invalid_migration_file")
    return info.st_size


def open_child(fd, name, create=False):
    if create:
        try:
            os.mkdir(name, mode=0o750, dir_fd=fd)
            os.fsync(fd)
        except FileExistsError:
            pass

    child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
    if os.fstat(child).st_dev != os.fstat(fd).st_dev:
        os.close(child)
        raise StorageError("migration_nested_mount")
    return child


def inventory(kind, fd, videos):
    storage_column(kind)
    result = []

    for video in videos:
        name = video["storage_name"]
        expected = {
            "video/mp4": ".mp4",
            "video/webm": ".webm",
        }.get(video["media_type"])

        if not VIDEO_NAME_RE.fullmatch(name):
            raise StorageError("invalid_video_name")
        if not expected or not name.endswith(expected):
            raise StorageError("invalid_video_type")

        if kind == "video":
            size = file_size(fd, name)
            if size != video["byte_size"]:
                raise StorageError("migration_size_mismatch")
            result.append({
                "video_id": video["id"],
                "relative_path": name,
                "byte_size": size,
            })
            continue

        if video["media_type"] != "video/mp4":
            continue

        if not validate_storage_name(name):
            raise StorageError("invalid_hls_name")

        directory = name[:32]

        try:
            child = open_child(fd, directory)
        except FileNotFoundError:
            continue

        try:
            names = sorted(os.listdir(child))

            if names and "index.m3u8" not in names:
                raise StorageError("migration_hls_playlist_missing")

            if names:
                verify_playlist(child, names)

            for filename in names:
                if not validate_hls_filename(filename):
                    raise StorageError("invalid_hls_filename")

                result.append({
                    "video_id": video["id"],
                    "relative_path": directory + "/" + filename,
                    "byte_size": file_size(child, filename),
                })
        finally:
            os.close(child)

    return result


def refresh_counters(conn, job_id):
    db.execute("""
        UPDATE video_storage_migrations m
        SET total_files = x.total_files,
            copied_files = x.copied_files,
            total_bytes = x.total_bytes,
            copied_bytes = x.copied_bytes,
            updated_at = now()
        FROM (
            SELECT count(*) AS total_files,
                count(*) FILTER (
                    WHERE status = 'verified'
                ) AS copied_files,
                COALESCE(sum(byte_size),0) AS total_bytes,
                COALESCE(sum(byte_size) FILTER (
                    WHERE status = 'verified'
                ),0) AS copied_bytes
            FROM video_storage_migration_files
            WHERE migration_id = %s
        ) x
        WHERE m.id = %s
    """, (job_id, job_id), conn=conn)


def reconcile_inventory(conn, job, items):
    old = db.query("""
        SELECT * FROM video_storage_migration_files
        WHERE migration_id = %s ORDER BY relative_path
    """, (job["id"],), conn=conn)

    current = {item["relative_path"]: item for item in items}
    existing = {item["relative_path"]: item for item in old}

    if len(current) != len(items):
        raise StorageError("duplicate_migration_path")

    for path, item in existing.items():
        new = current.get(path)
        if (
            new is None
            or str(new["video_id"]) != str(item["video_id"])
            or new["byte_size"] != item["byte_size"]
        ):
            raise StorageError("migration_inventory_changed")

    added = 0
    for path, item in current.items():
        if path in existing:
            continue
        db.execute("""
            INSERT INTO video_storage_migration_files
                (migration_id,video_id,relative_path,byte_size)
            VALUES (%s,%s,%s,%s)
        """, (
            job["id"], item["video_id"], path, item["byte_size"],
        ), conn=conn)
        added += 1

    refresh_counters(conn, job["id"])
    return added


def source_inventory(conn, job, fd):
    column = storage_column(job["kind"])
    videos = db.query(f"""
        SELECT id,storage_name,media_type,byte_size
        FROM video_uploads
        WHERE {column} = %s ORDER BY id
    """, (job["source_location_id"],), conn=conn)
    return inventory(job["kind"], fd, videos)


def prepare_job(job_id, conn=None):
    with migration_transaction(conn) as conn:
        lock_storage_settings(conn, exclusive=True)
        job = get_job(job_id, conn, lock=True)

        if job["status"] not in ACTIVE:
            raise StorageError("migration_not_active")

        source = get_location(
            job["source_location_id"], job["kind"], conn=conn,
        )

        with open_verified_location(source) as fd:
            reconcile_inventory(
                conn, job, source_inventory(conn, job, fd),
            )

        db.execute("""
            UPDATE video_storage_migrations
            SET status = 'copying', updated_at = now()
            WHERE id = %s
        """, (job_id,), conn=conn)

        return get_job(job_id, conn)


def split_file_path(kind, path):
    parts = normalize_relative_path(path).split("/")

    if kind == "video":
        valid = len(parts) == 1 and VIDEO_NAME_RE.fullmatch(parts[0])
    elif kind == "hls":
        valid = (
            len(parts) == 2
            and validate_storage_name(parts[0] + ".mp4")
            and validate_hls_filename(parts[1])
        )
    else:
        raise StorageError("invalid_kind")

    if not valid:
        raise StorageError("invalid_migration_path")
    return parts


def copy_item(kind, src, dst, item):
    parts = split_file_path(kind, item["relative_path"])
    kwargs = {
        "expected_size": item["byte_size"],
        "expected_sha256": item.get("sha256"),
    }

    if item.get("id") is not None:
        kwargs["item_id"] = item["id"]

    if kind == "video":
        return copy_verified(src, dst, parts[0], **kwargs)

    a = open_child(src, parts[0])
    try:
        b = open_child(dst, parts[0], create=True)
        try:
            return copy_verified(a, b, parts[1], **kwargs)
        finally:
            os.close(b)
    finally:
        os.close(a)


def verify_item(kind, src, dst, item):
    parts = split_file_path(kind, item["relative_path"])
    expected = (item["byte_size"], item["sha256"])

    if kind == "video":
        original = digest_file(src, parts[0])
        copied = digest_file(dst, parts[0])
    else:
        a = open_child(src, parts[0])
        try:
            b = open_child(dst, parts[0])
            try:
                original = digest_file(a, parts[1])
                copied = digest_file(b, parts[1])
            finally:
                os.close(b)
        finally:
            os.close(a)

    if original != expected or copied != expected:
        raise StorageError("migration_verification_failed")


def copy_next(job_id, conn=None):
    with migration_transaction(conn) as conn:
        job = get_job(job_id, conn, lock=True)

        if job["status"] != "copying":
            raise StorageError("migration_not_copying")

        item = db.query("""
            SELECT * FROM video_storage_migration_files
            WHERE migration_id = %s AND status <> 'verified'
            ORDER BY relative_path LIMIT 1 FOR UPDATE
        """, (job_id,), one=True, conn=conn)

        if not item:
            return False

        source = get_location(
            job["source_location_id"], job["kind"], conn=conn,
        )
        target = get_location(
            job["target_location_id"], job["kind"], conn=conn,
        )

        with open_verified_location(source) as src:
            with open_verified_location(target, write=True) as dst:
                result = copy_item(job["kind"], src, dst, item)

        db.execute("""
            UPDATE video_storage_migration_files
            SET status = 'verified', sha256 = %s,
                attempts = attempts + 1,
                verified_at = now(), error_code = NULL
            WHERE id = %s
        """, (result["sha256"], item["id"]), conn=conn)

        refresh_counters(conn, job_id)
        return True


def verify_hls_target(conn, job, target_fd, journal):
    if job["kind"] != "hls":
        return

    videos = db.query("""
        SELECT id,storage_name,media_type,byte_size
        FROM video_uploads
        WHERE hls_storage_id = %s
        ORDER BY id
    """, (job["source_location_id"],), conn=conn)

    expected = {
        item["relative_path"]: (
            str(item["video_id"]),
            item["byte_size"],
        )
        for item in journal
    }

    actual = {
        item["relative_path"]: (
            str(item["video_id"]),
            item["byte_size"],
        )
        for item in inventory("hls", target_fd, videos)
    }

    if actual != expected:
        raise StorageError("migration_hls_target_mismatch")


def finalize_job(job_id, conn=None):
    with migration_transaction(conn) as conn:
        lock_storage_settings(conn, exclusive=True)
        job = get_job(job_id, conn, lock=True)

        if job["status"] not in ACTIVE:
            raise StorageError("migration_not_active")

        current = db.query("""
            SELECT location_id,revision FROM video_storage_settings
            WHERE kind = %s FOR UPDATE
        """, (job["kind"],), one=True, conn=conn)

        if (
            not current
            or str(current["location_id"])
            != str(job["source_location_id"])
        ):
            raise StorageError("migration_source_changed")

        source = get_location(
            job["source_location_id"], job["kind"], conn=conn,
        )
        target = get_location(
            job["target_location_id"], job["kind"], conn=conn,
        )

        with open_verified_location(source) as src:
            with open_verified_location(target, write=True) as dst:
                reconcile_inventory(
                    conn, job, source_inventory(conn, job, src),
                )

                journal = db.query("""
                    SELECT * FROM video_storage_migration_files
                    WHERE migration_id = %s ORDER BY relative_path
                """, (job_id,), conn=conn)

                if any(x["status"] != "verified" for x in journal):
                    db.execute("""
                        UPDATE video_storage_migrations
                        SET status = 'copying', updated_at = now()
                        WHERE id = %s
                    """, (job_id,), conn=conn)
                    return False

                for item in journal:
                    verify_item(job["kind"], src, dst, item)

                verify_hls_target(conn, job, dst, journal)

                column = storage_column(job["kind"])

                updated = db.execute(f"""
                    UPDATE video_uploads SET {column} = %s
                    WHERE {column} = %s
                """, (
                    job["target_location_id"],
                    job["source_location_id"],
                ), conn=conn)

                db.execute("""
                    UPDATE video_storage_settings
                    SET location_id = %s, revision = revision + 1,
                        updated_at = now()
                    WHERE kind = %s
                """, (
                    job["target_location_id"], job["kind"],
                ), conn=conn)

                db.execute("""
                    UPDATE video_storage_migrations
                    SET status = 'completed', finished_at = now(),
                        updated_at = now(), error_code = NULL
                    WHERE id = %s
                """, (job_id,), conn=conn)

                audit.log(
                    job["requested_by"],
                    "video_storage.migration.complete",
                    "video_storage_migration", job_id,
                    details={
                        "kind": job["kind"],
                        "updated_videos": updated,
                        "verified_files": len(journal),
                    },
                    conn=conn,
                )

        return True
