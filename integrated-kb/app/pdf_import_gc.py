"""Conservative garbage collection for expired PDF imports."""

import logging
import os
import re
import stat

from pathlib import Path

from . import db
from .pdf_multipart import PDF_DIR
from .pdf_image_storage import PDF_IMAGE_DIR
from .pdf_import_repository import normalize_uuid


logger = logging.getLogger(__name__)

BATCH_SIZE = 10

# Additional grace period protects against a worker
# finishing an interrupted conversion.
GRACE_SECONDS = 600

RETRY_SECONDS = 300


def validate_storage_name(kind, name):

    patterns = {
        "pdf": r"[0-9a-f]{32}\.pdf",
        "image": r"[0-9a-f]{32}\.png",
    }

    if kind not in patterns:
        raise ValueError("Invalid storage kind")

    if (
        not isinstance(name, str)
        or not re.fullmatch(patterns[kind], name)
    ):
        raise ValueError("Invalid storage name")

    return name


def remove_storage_file(kind, name, *, directories=None):

    name = validate_storage_name(kind, name)

    if directories is None:
        directories = {
            "pdf": PDF_DIR,
            "image": PDF_IMAGE_DIR,
        }

    directory = Path(directories[kind])

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    fd = os.open(directory, flags)

    try:

        try:
            info = os.stat(
                name,
                dir_fd=fd,
                follow_symlinks=False,
            )

        except FileNotFoundError:
            return "missing"

        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Unexpected storage file type")

        try:
            os.unlink(name, dir_fd=fd)

        except FileNotFoundError:
            return "missing"

        return "removed"

    finally:
        os.close(fd)


def enqueue_file(kind, name, *, conn):

    validate_storage_name(kind, name)

    db.execute(
        """
        INSERT INTO pdf_import_file_gc (
            storage_kind,
            storage_name
        )
        VALUES (%s, %s)
        ON CONFLICT (
            storage_kind,
            storage_name
        ) DO NOTHING
        """,
        (kind, name),
        conn=conn,
    )


def enqueue_one_expired_import():

    with db.transaction() as conn:

        job = db.query(
            """
            SELECT i.id, i.pdf_id
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE i.status = 'expired'
              AND i.expires_at <= clock_timestamp()
              AND i.updated_at <= clock_timestamp()
                  - (%s * INTERVAL '1 second')
              AND p.page_id IS NULL
            ORDER BY i.id
            LIMIT 1
            FOR UPDATE OF i SKIP LOCKED
            """,
            (GRACE_SECONDS,),
            one=True,
            conn=conn,
        )

        if job is None:
            return False

        import_id = normalize_uuid(job["id"])
        pdf_id = normalize_uuid(job["pdf_id"])

        pdf = db.query(
            """
            SELECT id, page_id, storage_name
            FROM pdf_uploads
            WHERE id = %s
            FOR UPDATE
            """,
            (pdf_id,),
            one=True,
            conn=conn,
        )

        if pdf is None or pdf["page_id"] is not None:
            return False

        current = db.query(
            """
            SELECT id
            FROM pdf_imports
            WHERE id = %s
              AND pdf_id = %s
              AND status = 'expired'
              AND expires_at <= clock_timestamp()
              AND worker_token IS NULL
              AND lease_expires_at IS NULL
            """,
            (import_id, pdf_id),
            one=True,
            conn=conn,
        )

        if current is None:
            return False

        if pdf["storage_name"] != (
            pdf_id.replace("-", "") + ".pdf"
        ):
            raise ValueError("Original PDF name mismatch")

        images = db.query(
            """
            SELECT id, storage_name
            FROM pdf_import_images
            WHERE import_id = %s
            ORDER BY id
            FOR UPDATE
            """,
            (import_id,),
            conn=conn,
        )

        for image in images:

            image_id = normalize_uuid(image["id"])

            if image["storage_name"] != (
                image_id.replace("-", "") + ".png"
            ):
                raise ValueError("Image name mismatch")

            enqueue_file(
                "image",
                image["storage_name"],
                conn=conn,
            )

        enqueue_file(
            "pdf",
            pdf["storage_name"],
            conn=conn,
        )

        removed_images = db.execute(
            """
            DELETE FROM pdf_import_images
            WHERE import_id = %s
            """,
            (import_id,),
            conn=conn,
        )

        if removed_images != len(images):
            raise RuntimeError("Image deletion mismatch")

        removed_import = db.execute(
            """
            DELETE FROM pdf_imports
            WHERE id = %s
              AND status = 'expired'
            """,
            (import_id,),
            conn=conn,
        )

        if removed_import != 1:
            raise RuntimeError("Import deletion mismatch")

        removed_pdf = db.execute(
            """
            DELETE FROM pdf_uploads
            WHERE id = %s
              AND page_id IS NULL
            """,
            (pdf_id,),
            conn=conn,
        )

        if removed_pdf != 1:
            raise RuntimeError("PDF deletion mismatch")

    return True


def process_one_file():

    with db.transaction() as conn:

        item = db.query(
            """
            SELECT id, storage_kind, storage_name
            FROM pdf_import_file_gc
            WHERE next_attempt_at <= clock_timestamp()
            ORDER BY next_attempt_at, id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
            """,
            one=True,
            conn=conn,
        )

        if item is None:
            return "idle"

        kind = item["storage_kind"]
        name = item["storage_name"]

        validate_storage_name(kind, name)

        # Never delete a file that is currently registered.
        registered = db.query(
            """
            SELECT (
                EXISTS (
                    SELECT 1
                    FROM pdf_uploads
                    WHERE storage_name = %s
                )
                OR EXISTS (
                    SELECT 1
                    FROM pdf_import_images
                    WHERE storage_name = %s
                )
            ) AS present
            """,
            (name, name),
            one=True,
            conn=conn,
        )

        if registered["present"]:

            logger.warning(
                "Registered PDF asset preserved"
            )

            outcome = "preserved"

        else:

            try:
                outcome = remove_storage_file(kind, name)

            except (OSError, ValueError):

                db.execute(
                    """
                    UPDATE pdf_import_file_gc
                    SET attempt_count = LEAST(
                            attempt_count::bigint + 1,
                            2147483647
                        )::integer,
                        next_attempt_at =
                            clock_timestamp()
                            + (%s * INTERVAL '1 second')
                    WHERE id = %s
                    """,
                    (RETRY_SECONDS, item["id"]),
                    conn=conn,
                )

                logger.warning(
                    "PDF asset deletion deferred"
                )

                return "deferred"

        db.execute(
            """
            DELETE FROM pdf_import_file_gc
            WHERE id = %s
            """,
            (item["id"],),
            conn=conn,
        )

        return outcome


def run_cleanup(*, batch_size=BATCH_SIZE):

    if (
        type(batch_size) is not int
        or not 1 <= batch_size <= 100
    ):
        raise ValueError("Invalid cleanup batch size")

    result = {
        "imports": 0,
        "removed": 0,
        "missing": 0,
        "preserved": 0,
        "deferred": 0,
    }

    for _ in range(batch_size):

        if not enqueue_one_expired_import():
            break

        result["imports"] += 1

    for _ in range(batch_size):

        outcome = process_one_file()

        if outcome == "idle":
            break

        result[outcome] += 1

    return result
