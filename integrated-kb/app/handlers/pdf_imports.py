"""Authenticated PDF article import endpoints."""

import os

from pathlib import Path

from .. import access, db
from .. import pdf_import_repository as repository

from ..pdf_multipart import (
    PDF_DIR,
    parse_pdf_upload,
)

from ..utils import json_response

from .pdfs import (
    MAX_REQUEST_SIZE,
    require_upload_csrf,
)


def register(router):

    router.route(
        "POST",
        "/api/pdf-imports",
    )(upload_import)

    router.route(
        "GET",
        "/api/pdf-imports/<import_id>",
    )(get_import_status)

    router.route(
        "GET",
        "/api/pdf-imports/<import_id>/preview",
    )(get_import_preview)

    router.route(
        "DELETE",
        "/api/pdf-imports/<import_id>",
    )(delete_import)

    router.route(
        "POST",
        "/api/pdf-imports/<import_id>/review",
    )(review_import_handler)





def upload_import(req):

    user = require_upload_csrf(req)

    space_id = repository.normalize_uuid(
        req.q("space_id")
    )

    if not access.space(
        user,
        space_id,
        write=True,
    ):
        raise PermissionError("Space access denied")

    content_type = req.environ.get(
        "CONTENT_TYPE", ""
    )

    if not content_type.lower().startswith(
        "multipart/form-data;"
    ):
        raise ValueError("multipart/form-data required")

    try:
        content_length = int(
            req.environ.get("CONTENT_LENGTH", "")
        )
    except (TypeError, ValueError):
        raise ValueError("Content-Length required")

    if content_length <= 0:
        raise ValueError("Empty upload")

    if content_length > MAX_REQUEST_SIZE:
        return json_response(
            {"error": "Upload exceeds 50 MiB limit"},
            "413 Content Too Large",
        )

    if repository.count_active_imports(
        user["user_id"]
    ) >= repository.MAX_ACTIVE_IMPORTS_PER_USER:

        return json_response(
            {"error": "Active PDF import limit reached"},
            "429 Too Many Requests",
        )

    upload = parse_pdf_upload(req.environ)

    temp_path = Path(upload["temp_path"])

    pdf_id = repository.normalize_uuid(
        upload["id"]
    )

    storage_name = (
        pdf_id.replace("-", "") + ".pdf"
    )

    final_path = Path(PDF_DIR) / storage_name

    linked = False
    commit_started = False

    try:

        with db.transaction() as conn:

            result = repository.create_import(
                user,
                space_id,
                upload,
                storage_name,
                conn=conn,
            )

            os.link(temp_path, final_path)

            linked = True

            temp_path.unlink()

            commit_started = True

    except repository.ImportLimitError:

        return json_response(
            {"error": "Active PDF import limit reached"},
            "429 Too Many Requests",
        )

    except BaseException:

        if linked and not commit_started:
            final_path.unlink(missing_ok=True)

        raise

    finally:

        temp_path.unlink(missing_ok=True)

    return json_response(
        result,
        "202 Accepted",
    )


def import_not_found():

    return json_response(
        {"error": "PDF import not found"},
        "404 Not Found",
    )


def load_accessible_import(req, import_id):

    if not req.user:
        raise PermissionError("Authentication required")

    try:
        import_id = repository.normalize_uuid(import_id)
    except (ValueError, TypeError, AttributeError):
        return None

    job = repository.get_owned_import(
        import_id,
        req.user["user_id"],
    )

    if job is None:
        return None

    if not access.space(
        req.user,
        job["space_id"],
        write=True,
    ):
        return None

    return job


def public_import_status(job):

    from datetime import datetime, timezone

    status = job["status"]

    if (
        status != "saved"
        and job["expires_at"] <= datetime.now(timezone.utc)
    ):
        status = "expired"

    result = {
        "id": str(job["id"]),
        "pdf_id": str(job["pdf_id"]),
        "space_id": str(job["space_id"]),
        "filename": job["filename"],
        "status": status,
        "revision": job["revision"],
        "title": job["title"],
        "page_count": job["page_count"],
        "error_code": job["error_code"],
        "created_at": job["created_at"].isoformat(),
        "updated_at": job["updated_at"].isoformat(),
        "expires_at": job["expires_at"].isoformat(),
        "preview_available": status == "ready",
    }

    if status == "ready":
        result["preview_url"] = (
            "/api/pdf-imports/"
            + str(job["id"])
            + "/preview"
        )

    return result


def get_import_status(req, import_id):

    job = load_accessible_import(req, import_id)

    if job is None:
        return import_not_found()

    return json_response(
        public_import_status(job)
    )


def get_import_preview(req, import_id):

    job = load_accessible_import(req, import_id)

    if job is None:
        return import_not_found()

    status = public_import_status(job)

    if status["status"] == "expired":
        return json_response(
            {"error": "PDF import expired"},
            "410 Gone",
        )

    if status["status"] != "ready":
        return json_response(
            {
                "error": "PDF preview unavailable",
                "status": status["status"],
            },
            "409 Conflict",
        )

    html = db.query(
        """
        SELECT preview_html
        FROM pdf_imports
        WHERE id = %s
          AND revision = %s
          AND status = 'ready'
          AND expires_at > clock_timestamp()
        """,
        (job["id"], job["revision"]),
        one=True,
    )

    if not html or not html["preview_html"]:
        return json_response(
            {"error": "PDF preview changed"},
            "409 Conflict",
        )

    return json_response({
        **status,
        "html": html["preview_html"],
        "warnings": job["warnings"],
        "scan_candidates": job["scan_candidates"],
        "excluded_scan_pages": job["excluded_scan_pages"],
        "pdf_url": "/api/pdfs/" + str(job["pdf_id"]),
    })


def delete_import(req, import_id):

    user = require_upload_csrf(req)

    try:
        import_id = repository.normalize_uuid(import_id)
    except (ValueError, TypeError, AttributeError):
        return import_not_found()

    raw_revision = req.q("revision")

    if (
        not isinstance(raw_revision, str)
        or not raw_revision.isascii()
        or not raw_revision.isdigit()
        or len(raw_revision) > 10
    ):
        raise ValueError("Import revision required")

    revision = int(raw_revision)

    if revision > 2147483647:
        raise ValueError("Invalid import revision")

    outcome = repository.cancel_import(
        import_id,
        user,
        revision,
    )

    if outcome == "not_found":
        return import_not_found()

    if outcome == "expired":
        return json_response(
            {"error": "PDF import expired"},
            "410 Gone",
        )

    if outcome == "conflict":
        return json_response(
            {"error": "PDF import cannot be cancelled or has changed"},
            "409 Conflict",
        )

    if outcome != "cancelled":
        raise RuntimeError("Unknown cancellation outcome")

    return json_response({
        "id": import_id,
        "status": "cancelled",
    })


MAX_REVIEW_REQUEST_SIZE = 8192


def review_import_handler(req, import_id):

    user = require_upload_csrf(req)

    try:
        import_id = repository.normalize_uuid(import_id)
    except (ValueError, TypeError, AttributeError):
        return import_not_found()

    content_type = req.environ.get(
        "CONTENT_TYPE", ""
    ).split(";", 1)[0].strip().lower()

    if content_type != "application/json":
        return json_response(
            {"error": "application/json required"},
            "415 Unsupported Media Type",
        )

    try:
        length = int(
            req.environ.get("CONTENT_LENGTH", "")
        )
    except (TypeError, ValueError):
        raise ValueError("Content-Length required")

    if length <= 0:
        raise ValueError("Empty review request")

    if length > MAX_REVIEW_REQUEST_SIZE:
        return json_response(
            {"error": "Review request too large"},
            "413 Content Too Large",
        )

    try:
        payload = req.json()
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("Invalid review JSON")

    if (
        not isinstance(payload, dict)
        or set(payload) != {
            "revision", "confirmed_pages"
        }
    ):
        raise ValueError("Invalid review request")

    revision = payload["revision"]
    pages = payload["confirmed_pages"]

    if (
        type(revision) is not int
        or not 0 <= revision <= 2147483647
    ):
        raise ValueError("Invalid import revision")

    if (
        not isinstance(pages, list)
        or len(pages) > 300
        or any(
            type(number) is not int
            or not 1 <= number <= 300
            for number in pages
        )
        or len(set(pages)) != len(pages)
    ):
        raise ValueError("Invalid confirmed pages")

    outcome = repository.review_import(
        import_id,
        user,
        revision,
        pages,
    )

    if outcome == "not_found":
        return import_not_found()

    if outcome == "expired":
        return json_response(
            {"error": "PDF import expired"},
            "410 Gone",
        )

    if outcome == "conflict":
        return json_response(
            {"error": "PDF import has changed or is unavailable"},
            "409 Conflict",
        )

    if outcome != "ready":
        raise RuntimeError("Unknown review outcome")

    return json_response({
        "id": import_id,
        "status": "ready",
        "revision": revision + int(bool(pages)),
        "confirmed_pages": sorted(pages),
        "preview_url": (
            "/api/pdf-imports/"
            + import_id
            + "/preview"
        ),
    })
