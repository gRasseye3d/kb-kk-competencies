"""Database repository for PDF article import jobs."""

from uuid import UUID

from . import db


IMPORT_STATUSES = frozenset({
    "queued",
    "processing",
    "ready",
    "failed",
    "cancelled",
    "expired",
    "saved",
})

ACTIVE_STATUSES = frozenset({
    "queued",
    "processing",
    "ready",
})

MAX_ACTIVE_IMPORTS_PER_USER = 3
MAX_PROCESSING_SECONDS = 600
IMPORT_EXPIRATION_HOURS = 24
MAX_PREVIEW_HTML_LENGTH = 500000


def normalize_uuid(value):
    """Validate and normalize a UUID identifier."""

    if not isinstance(value, (str, UUID)):
        raise ValueError("Invalid UUID identifier")

    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid UUID identifier") from None


IMPORT_SELECT = """
    SELECT
        i.id,
        i.pdf_id,
        i.space_id,
        i.status,
        i.revision,
        i.title,
        i.page_count,
        i.warnings,
        i.scan_candidates,
        i.excluded_scan_pages,
        i.attempt_count,
        i.error_code,
        i.created_at,
        i.updated_at,
        i.started_at,
        i.finished_at,
        i.expires_at,
        p.uploaded_by,
        p.page_id,
        p.filename,
        p.storage_name,
        p.media_type,
        p.byte_size,
        p.checksum_sha256
    FROM pdf_imports AS i
    JOIN pdf_uploads AS p
        ON p.id = i.pdf_id
"""


def get_import(import_id, *, conn=None):
    """Return internal job metadata by identifier."""

    import_id = normalize_uuid(import_id)

    return db.query(
        IMPORT_SELECT + " WHERE i.id = %s",
        (import_id,),
        one=True,
        conn=conn,
    )


def get_owned_import(import_id, user_id, *, conn=None):
    """Return job metadata only for its original uploader."""

    import_id = normalize_uuid(import_id)
    user_id = normalize_uuid(user_id)

    return db.query(
        IMPORT_SELECT + """
            WHERE i.id = %s
              AND p.uploaded_by = %s
        """,
        (import_id, user_id),
        one=True,
        conn=conn,
    )


def count_active_imports(user_id, *, conn=None):
    """Count non-expired active jobs belonging to a user."""

    user_id = normalize_uuid(user_id)

    row = db.query(
        """
        SELECT COUNT(*) AS total
        FROM pdf_imports AS i
        JOIN pdf_uploads AS p
            ON p.id = i.pdf_id
        WHERE p.uploaded_by = %s
          AND i.status IN ('queued', 'processing', 'ready')
          AND i.expires_at > now()
        """,
        (user_id,),
        one=True,
        conn=conn,
    )

    return int(row["total"])


def get_queue_statistics(*, conn=None):
    """Return internal queue counts grouped by status."""

    rows = db.query(
        """
        SELECT status, COUNT(*) AS total
        FROM pdf_imports
        GROUP BY status
        """,
        conn=conn,
    )

    result = {
        status: 0
        for status in sorted(IMPORT_STATUSES)
    }

    for row in rows:
        status = row["status"]

        if status not in IMPORT_STATUSES:
            raise RuntimeError("Unknown PDF import status")

        result[status] = int(row["total"])

    return result



def claim_next_import(*, conn=None):
    """Atomically claim the oldest available PDF import."""

    return db.query(
        """
        WITH candidate AS (
            SELECT i.id
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE i.status = 'queued'
              AND i.expires_at > clock_timestamp()
              AND p.page_id IS NULL
            ORDER BY i.created_at, i.id
            LIMIT 1
            FOR UPDATE OF i SKIP LOCKED
        ),
        claimed AS (
            UPDATE pdf_imports AS i
            SET
                status = 'processing',
                worker_token = gen_random_uuid(),
                lease_expires_at = LEAST(
                    i.expires_at,
                    clock_timestamp()
                    + (%s * INTERVAL '1 second')
                ),
                attempt_count = i.attempt_count + 1,
                revision = i.revision + 1,
                started_at = clock_timestamp(),
                updated_at = clock_timestamp(),
                finished_at = NULL,
                error_code = NULL
            FROM candidate AS c
            WHERE i.id = c.id
            RETURNING i.*
        )
        SELECT
            c.id,
            c.pdf_id,
            c.space_id,
            c.status,
            c.revision,
            c.worker_token,
            c.lease_expires_at,
            c.attempt_count,
            c.started_at,
            c.expires_at,
            p.uploaded_by,
            p.filename,
            p.storage_name,
            p.media_type,
            p.byte_size,
            p.checksum_sha256
        FROM claimed AS c
        JOIN pdf_uploads AS p
            ON p.id = c.pdf_id
        """,
        (MAX_PROCESSING_SECONDS,),
        one=True,
        conn=conn,
    )



def has_valid_lease(import_id, worker_token, *, conn=None):
    """Check whether the worker still owns an active job."""

    import_id = normalize_uuid(import_id)
    worker_token = normalize_uuid(worker_token)

    row = db.query(
        """
        SELECT EXISTS (
            SELECT 1
            FROM pdf_imports
            WHERE id = %s
              AND worker_token = %s
              AND status = 'processing'
              AND lease_expires_at > clock_timestamp()
              AND expires_at > clock_timestamp()
        ) AS valid
        """,
        (import_id, worker_token),
        one=True,
        conn=conn,
    )

    return bool(row["valid"])


WORKER_ERROR_CODES = frozenset({
    "invalid_pdf",
    "conversion_limit",
    "conversion_failed",
    "processing_timeout",
    "source_missing",
    "source_invalid",
    "storage_failed",
    "preview_too_large",
    "internal_error",
})


def fail_import(
    import_id,
    worker_token,
    error_code,
    *,
    conn=None,
):
    """Fail a job only while its worker lease remains valid."""

    import_id = normalize_uuid(import_id)
    worker_token = normalize_uuid(worker_token)

    if error_code not in WORKER_ERROR_CODES:
        raise ValueError("Unknown PDF import error code")

    changed = db.execute(
        """
        UPDATE pdf_imports
        SET
            status = 'failed',
            error_code = %s,
            worker_token = NULL,
            lease_expires_at = NULL,
            finished_at = clock_timestamp(),
            updated_at = clock_timestamp(),
            revision = revision + 1
        WHERE id = %s
          AND worker_token = %s
          AND status = 'processing'
          AND lease_expires_at > clock_timestamp()
          AND expires_at > clock_timestamp()
        """,
        (error_code, import_id, worker_token),
        conn=conn,
    )

    return changed == 1


def expire_stale_imports(*, conn=None):
    """Expire old imports and fail jobs with timed-out leases."""

    if conn is None:
        with db.transaction() as own:
            return expire_stale_imports(conn=own)

    # Lock every eligible import in UUID order before
    # performing either bulk update.
    locked_rows = db.query(
        """
        SELECT id
        FROM pdf_imports
        WHERE (
            status IN (
                'queued',
                'processing',
                'ready',
                'failed',
                'cancelled'
            )
            AND expires_at <= clock_timestamp()
        )
        OR (
            status = 'processing'
            AND lease_expires_at <= clock_timestamp()
            AND expires_at > clock_timestamp()
        )
        ORDER BY id
        FOR UPDATE
        """,
        conn=conn,
    )

    locked_ids = sorted({
        normalize_uuid(row["id"])
        for row in locked_rows
    })

    if not locked_ids:
        return {
            "expired": 0,
            "timed_out": 0,
        }

    expired = db.execute(
        """
        UPDATE pdf_imports
        SET
            status = 'expired',
            worker_token = NULL,
            lease_expires_at = NULL,
            preview_html = NULL,
            scan_candidates = '[]'::jsonb,
            finished_at = COALESCE(
                finished_at,
                clock_timestamp()
            ),
            updated_at = clock_timestamp(),
            revision = revision + 1
        WHERE id = ANY(%s::uuid[])
          AND status IN (
            'queued',
            'processing',
            'ready',
            'failed',
            'cancelled'
        )
          AND expires_at <= clock_timestamp()
        """,
        (locked_ids,),
        conn=conn,
    )

    timed_out = db.execute(
        """
        UPDATE pdf_imports
        SET
            status = 'failed',
            error_code = 'processing_timeout',
            worker_token = NULL,
            lease_expires_at = NULL,
            finished_at = clock_timestamp(),
            updated_at = clock_timestamp(),
            revision = revision + 1
        WHERE id = ANY(%s::uuid[])
          AND status = 'processing'
          AND lease_expires_at <= clock_timestamp()
          AND expires_at > clock_timestamp()
        """,
        (locked_ids,),
        conn=conn,
    )

    return {
        "expired": expired,
        "timed_out": timed_out,
    }


class ImportLeaseLostError(RuntimeError):
    pass


def complete_import(
    import_id,
    worker_token,
    article,
):
    """Persist a prepared article and its images atomically."""

    from psycopg2.extras import Json

    import_id = normalize_uuid(import_id)
    worker_token = normalize_uuid(worker_token)
    pdf_id = normalize_uuid(article.pdf_id)

    if not 0 < len(article.html) <= MAX_PREVIEW_HTML_LENGTH:
        raise ValueError("Invalid preview HTML length")

    if not 0 < len(article.title) <= 500:
        raise ValueError("Invalid article title")

    if not 1 <= article.page_count <= 300:
        raise ValueError("Invalid page count")

    with db.transaction() as conn:

        # Lock and verify the import first.
        locked_import = db.query(
            """
            SELECT id, pdf_id
            FROM pdf_imports
            WHERE id = %s
            FOR UPDATE
            """,
            (import_id,),
            one=True,
            conn=conn,
        )

        if locked_import is None:
            raise ImportLeaseLostError("Import is no longer owned by worker")

        # Lock and verify the original PDF second.
        locked_pdf = db.query(
            """
            SELECT id
            FROM pdf_uploads
            WHERE id = %s
            FOR UPDATE
            """,
            (locked_import["pdf_id"],),
            one=True,
            conn=conn,
        )

        if locked_pdf is None:
            raise ImportLeaseLostError("Import is no longer owned by worker")

        # Read current metadata after both locks are held.
        job = db.query(
            """
            SELECT i.id
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE i.id = %s
              AND i.pdf_id = %s
              AND i.worker_token = %s
              AND i.status = 'processing'
              AND i.lease_expires_at > clock_timestamp()
              AND i.expires_at > clock_timestamp()
              AND p.page_id IS NULL
            """,
            (import_id, pdf_id, worker_token),
            one=True,
            conn=conn,
        )

        if job is None:
            raise ImportLeaseLostError(
                "Import is no longer owned by worker"
            )

        for image in article.images:

            changed = db.execute(
                """
                INSERT INTO pdf_import_images (
                    id,
                    import_id,
                    source_filename,
                    storage_name,
                    media_type,
                    width,
                    height,
                    byte_size,
                    checksum_sha256
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
                """,
                (
                    normalize_uuid(image.id),
                    import_id,
                    image.source_filename,
                    image.storage_name,
                    image.media_type,
                    image.width,
                    image.height,
                    image.byte_size,
                    image.checksum_sha256,
                ),
                conn=conn,
            )

            if changed != 1:
                raise RuntimeError(
                    "Image registration failed"
                )

        changed = db.execute(
            """
            UPDATE pdf_imports
            SET
                status = 'ready',
                title = %s,
                preview_html = %s,
                page_count = %s,
                warnings = %s,
                scan_candidates = %s,
                excluded_scan_pages = '[]'::jsonb,
                worker_token = NULL,
                lease_expires_at = NULL,
                error_code = NULL,
                finished_at = clock_timestamp(),
                updated_at = clock_timestamp(),
                revision = revision + 1
            WHERE id = %s
              AND pdf_id = %s
              AND worker_token = %s
              AND status = 'processing'
              AND lease_expires_at > clock_timestamp()
              AND expires_at > clock_timestamp()
            """,
            (
                article.title,
                article.html,
                article.page_count,
                Json(list(article.warnings)),
                Json(list(article.scan_candidates)),
                import_id,
                pdf_id,
                worker_token,
            ),
            conn=conn,
        )

        if changed != 1:
            raise ImportLeaseLostError(
                "Worker lease expired before completion"
            )

    return True


class ImportLimitError(RuntimeError):
    pass


def create_import(
    user,
    space_id,
    upload,
    storage_name,
    *,
    conn,
):
    """Register an original PDF and enqueue its conversion."""

    from uuid import uuid4
    from . import access

    user_id = normalize_uuid(user["user_id"])
    space_id = normalize_uuid(space_id)
    pdf_id = normalize_uuid(upload["id"])

    if storage_name != pdf_id.replace("-", "") + ".pdf":
        raise ValueError("Invalid PDF storage name")

    if upload["media_type"] != "application/pdf":
        raise ValueError("Invalid PDF media type")

    if not 0 < upload["byte_size"] <= 50 * 1024 * 1024:
        raise ValueError("Invalid PDF size")

    account = db.query(
        """
        SELECT id
        FROM users
        WHERE id = %s
          AND is_active = TRUE
        FOR UPDATE
        """,
        (user_id,),
        one=True,
        conn=conn,
    )

    if account is None:
        raise PermissionError("Account unavailable")

    if not access.space(
        user,
        space_id,
        write=True,
        conn=conn,
    ):
        raise PermissionError("Space access denied")

    if count_active_imports(
        user_id,
        conn=conn,
    ) >= MAX_ACTIVE_IMPORTS_PER_USER:
        raise ImportLimitError(
            "Active PDF import limit reached"
        )

    import_id = str(uuid4())

    db.execute(
        """
        INSERT INTO pdf_uploads (
            id,
            uploaded_by,
            page_id,
            filename,
            storage_name,
            media_type,
            byte_size,
            checksum_sha256
        )
        VALUES (
            %s, %s, NULL, %s,
            %s, %s, %s, %s
        )
        """,
        (
            pdf_id,
            user_id,
            upload["filename"],
            storage_name,
            upload["media_type"],
            upload["byte_size"],
            upload["checksum_sha256"],
        ),
        conn=conn,
    )

    db.execute(
        """
        INSERT INTO pdf_imports (
            id,
            pdf_id,
            space_id
        )
        VALUES (%s, %s, %s)
        """,
        (
            import_id,
            pdf_id,
            space_id,
        ),
        conn=conn,
    )

    return {
        "id": import_id,
        "pdf_id": pdf_id,
        "space_id": space_id,
        "status": "queued",
        "revision": 0,
        "filename": upload["filename"],
    }


def cancel_import(
    import_id,
    user,
    expected_revision,
):
    """Cancel an owned import without deleting its files."""

    from . import access

    import_id = normalize_uuid(import_id)
    user_id = normalize_uuid(user["user_id"])

    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("Invalid import revision")

    with db.transaction() as conn:

        # Lock and verify the import first.
        locked_import = db.query(
            """
            SELECT i.id, i.pdf_id
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p ON p.id = i.pdf_id
            WHERE i.id = %s
              AND p.uploaded_by = %s
            FOR UPDATE OF i
            """,
            (import_id, user_id),
            one=True,
            conn=conn,
        )

        if locked_import is None:
            return "not_found"

        # Lock and verify the original PDF second.
        locked_pdf = db.query(
            """
            SELECT id
            FROM pdf_uploads
            WHERE id = %s
              AND uploaded_by = %s
            FOR UPDATE
            """,
            (locked_import["pdf_id"], user_id),
            one=True,
            conn=conn,
        )

        if locked_pdf is None:
            return "not_found"

        # Read current metadata after both locks are held.
        job = db.query(
            """
            SELECT i.id, i.space_id, i.status,
                   i.revision, p.page_id,
                   i.expires_at <= clock_timestamp() AS expired
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p ON p.id = i.pdf_id
            WHERE i.id = %s
              AND p.uploaded_by = %s
            """,
            (import_id, user_id),
            one=True,
            conn=conn,
        )

        if job is None:
            return "not_found"

        if not access.space(
            user,
            job["space_id"],
            write=True,
            conn=conn,
        ):
            return "not_found"

        if job["page_id"] is not None:
            return "conflict"

        if job["expired"] or job["status"] == "expired":
            return "expired"

        if job["status"] == "cancelled":
            return "cancelled"

        if job["revision"] != expected_revision:
            return "conflict"

        if job["status"] not in (
            "queued", "processing", "ready", "failed"
        ):
            return "conflict"

        changed = db.execute(
            """
            UPDATE pdf_imports
            SET status = 'cancelled',
                worker_token = NULL,
                lease_expires_at = NULL,
                preview_html = NULL,
                scan_candidates = '[]'::jsonb,
                excluded_scan_pages = '[]'::jsonb,
                error_code = NULL,
                finished_at = clock_timestamp(),
                updated_at = clock_timestamp(),
                revision = revision + 1
            WHERE id = %s
              AND revision = %s
              AND expires_at > clock_timestamp()
              AND status IN (
                  'queued', 'processing', 'ready', 'failed'
              )
            """,
            (import_id, expected_revision),
            conn=conn,
        )

        return "cancelled" if changed == 1 else "conflict"


def review_import(
    import_id,
    user,
    expected_revision,
    confirmed_pages,
):
    """Persist explicitly confirmed scan exclusions."""

    from psycopg2.extras import Json

    from . import access
    from .content import clean
    from .pdf_links import extract_pdf_ids
    from .pdf_import_scan_review import exclude_scan_images

    import_id = normalize_uuid(import_id)
    user_id = normalize_uuid(user["user_id"])

    if (
        type(expected_revision) is not int
        or not 0 <= expected_revision <= 2147483647
    ):
        raise ValueError("Invalid import revision")

    if (
        not isinstance(confirmed_pages, list)
        or len(confirmed_pages) > 300
        or any(
            type(number) is not int
            or not 1 <= number <= 300
            for number in confirmed_pages
        )
        or len(set(confirmed_pages)) != len(confirmed_pages)
    ):
        raise ValueError("Invalid confirmed pages")

    with db.transaction() as conn:

        # Lock and verify the import first.
        locked_import = db.query(
            """
            SELECT i.id, i.pdf_id
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p ON p.id = i.pdf_id
            WHERE i.id = %s
              AND p.uploaded_by = %s
            FOR UPDATE OF i
            """,
            (import_id, user_id),
            one=True,
            conn=conn,
        )

        if locked_import is None:
            return "not_found"

        # Lock and verify the original PDF second.
        locked_pdf = db.query(
            """
            SELECT id
            FROM pdf_uploads
            WHERE id = %s
              AND uploaded_by = %s
            FOR UPDATE
            """,
            (locked_import["pdf_id"], user_id),
            one=True,
            conn=conn,
        )

        if locked_pdf is None:
            return "not_found"

        # Read current metadata after both locks are held.
        job = db.query(
            """
            SELECT i.id,
                   i.pdf_id,
                   i.space_id,
                   i.status,
                   i.revision,
                   i.preview_html,
                   i.page_count,
                   i.warnings,
                   i.scan_candidates,
                   i.excluded_scan_pages,
                   p.page_id,
                   i.expires_at <= clock_timestamp() AS expired
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p ON p.id = i.pdf_id
            WHERE i.id = %s
              AND p.uploaded_by = %s
            """,
            (import_id, user_id),
            one=True,
            conn=conn,
        )

        if job is None:
            return "not_found"

        if not access.space(
            user,
            job["space_id"],
            write=True,
            conn=conn,
        ):
            return "not_found"

        if job["page_id"] is not None:
            return "conflict"

        if job["expired"] or job["status"] == "expired":
            return "expired"

        if (
            job["status"] != "ready"
            or job["revision"] != expected_revision
        ):
            return "conflict"

        html = job["preview_html"]

        if not html or clean(html) != html:
            raise ValueError("Invalid stored preview")

        pdf_id = str(job["pdf_id"])

        if extract_pdf_ids(html) != {pdf_id}:
            raise ValueError("Original PDF attachment mismatch")

        updated = exclude_scan_images(
            html,
            job["scan_candidates"],
            confirmed_pages,
            job["page_count"],
        )

        if (
            not 0 < len(updated) <= MAX_PREVIEW_HTML_LENGTH
            or clean(updated) != updated
            or extract_pdf_ids(updated) != {pdf_id}
        ):
            raise ValueError("Invalid reviewed article")

        if not confirmed_pages:
            return "ready"

        requested = set(confirmed_pages)

        remaining = [
            candidate
            for candidate in job["scan_candidates"]
            if candidate["page_number"] not in requested
        ]

        excluded = sorted(
            set(job["excluded_scan_pages"]) | requested
        )

        warning = (
            "По подтверждению пользователя исключены "
            "изображения сканов страниц: "
            + ", ".join(map(str, sorted(requested)))
            + ". Сверьте текст с оригинальным PDF."
        )

        warnings = list(dict.fromkeys(
            job["warnings"] + [warning]
        ))

        changed = db.execute(
            """
            UPDATE pdf_imports
            SET preview_html = %s,
                warnings = %s,
                scan_candidates = %s,
                excluded_scan_pages = %s,
                revision = revision + 1,
                updated_at = clock_timestamp()
            WHERE id = %s
              AND revision = %s
              AND status = 'ready'
              AND expires_at > clock_timestamp()
            """,
            (
                updated,
                Json(warnings),
                Json(remaining),
                Json(excluded),
                import_id,
                expected_revision,
            ),
            conn=conn,
        )

        return "ready" if changed == 1 else "conflict"
