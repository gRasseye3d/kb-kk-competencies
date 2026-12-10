"""Background executor for persistent video storage migrations."""

import logging
import signal
import threading
from contextlib import closing

from . import db, audit
from .video_storage import StorageError
from . import video_storage_migration as migration


LOGGER = logging.getLogger(__name__)

POLL_INTERVAL = 5
WORKER_LOCK = (17017, 2)

STOP = threading.Event()


def request_stop(*args):
    STOP.set()


def acquire_worker_lock(conn):
    row = db.query(
        """
        SELECT pg_try_advisory_xact_lock(%s, %s)
            AS acquired
        """,
        WORKER_LOCK,
        one=True,
        conn=conn,
    )
    return bool(row and row["acquired"])


def next_job(conn=None):
    return db.query("""
        SELECT id
        FROM video_storage_migrations
        WHERE status IN (
            'pending',
            'copying',
            'verifying',
            'switching'
        )
        ORDER BY created_at, id
        LIMIT 1
    """, one=True, conn=conn)


def error_code(exc):
    if isinstance(exc, StorageError):
        code = str(exc)

        if (
            code
            and len(code) <= 80
            and code.isascii()
            and all(
                c.islower() or c.isdigit() or c == "_"
                for c in code
            )
        ):
            return code

        return "storage_error"

    if isinstance(exc, OSError):
        return "filesystem_error"

    return "migration_internal_error"


def mark_failed(job_id, code, conn=None):
    with migration.migration_transaction(conn) as conn:
        migration.lock_storage_settings(
            conn, exclusive=True,
        )

        job = migration.get_job(
            job_id, conn, lock=True,
        )

        if job["status"] not in migration.ACTIVE:
            return False

        db.execute("""
            UPDATE video_storage_migrations
            SET status = 'failed',
                error_code = %s,
                updated_at = now(),
                finished_at = now()
            WHERE id = %s
        """, (code, job_id), conn=conn)

        audit.log(
            job["requested_by"],
            "video_storage.migration.failed",
            "video_storage_migration",
            job_id,
            details={"error_code": code},
            conn=conn,
        )

        return True


def process_job(job_id, conn=None):
    if STOP.is_set():
        return "paused"

    migration.prepare_job(job_id, conn=conn)

    while not STOP.is_set():

        if migration.copy_next(job_id, conn=conn):
            continue

        if STOP.is_set():
            return "paused"

        if migration.finalize_job(job_id, conn=conn):
            return "completed"

        # New files appeared before the final switch.
        # They are now registered in the persistent journal.

    return "paused"


def acquire_session_lock(conn):
    row = db.query(
        "SELECT pg_try_advisory_lock(%s, %s) AS acquired",
        WORKER_LOCK,
        one=True,
        conn=conn,
    )
    conn.commit()
    return bool(row and row["acquired"])


def run_once():
    if STOP.is_set():
        return "stopped"

    with closing(db.get_conn()) as conn:
        if not acquire_session_lock(conn):
            return "busy"

        job = next_job(conn=conn)
        conn.commit()

        if not job:
            return "idle"

        job_id = job["id"]

        try:
            return process_job(job_id, conn=conn)

        except (StorageError, OSError) as exc:
            code = error_code(exc)

            LOGGER.warning(
                "Migration %s failed: %s",
                job_id, code,
            )

            if mark_failed(job_id, code, conn=conn):
                return "failed"

            return "inactive"

        except Exception:
            LOGGER.exception(
                "Migration %s interrupted",
                job_id,
            )
            raise



def run_forever():
    LOGGER.info("Video storage worker started")

    while not STOP.is_set():

        try:
            result = run_once()

            if result == "completed":
                LOGGER.info("Video migration completed")

        except Exception:
            LOGGER.exception("Worker iteration failed")

        STOP.wait(POLL_INTERVAL)

    LOGGER.info("Video storage worker stopped")


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    run_forever()


if __name__ == "__main__":
    main()
