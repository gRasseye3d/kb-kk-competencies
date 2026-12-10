"""Authenticated PDF uploads and protected delivery."""

import os
import stat
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from .. import access, db
from ..pdf_multipart import (
    MAX_PDF_SIZE,
    PDF_DIR,
    parse_pdf_upload,
)
from ..router import Response
from ..utils import json_response


MAX_REQUEST_SIZE = MAX_PDF_SIZE + 1024 * 1024


def register(router):
    router.route("POST", "/api/pdfs/upload")(upload_pdf)
    router.route("GET", "/api/pdfs/<pid>")(get_pdf)


def require_user(req):
    if not req.user:
        raise PermissionError("Authentication required")
    return req.user


def require_upload_csrf(req):
    user = require_user(req)

    supplied = req.headers.get("x-csrf-token", "")

    if not supplied or supplied != user["csrf_token"]:
        raise PermissionError("Invalid CSRF token")

    origin = req.headers.get("origin")

    if origin:
        parsed = urlsplit(origin)
        host = req.headers.get("host", "")

        if parsed.scheme != "https" or parsed.netloc != host:
            raise PermissionError("Cross-origin upload denied")

    return user


def upload_pdf(req):
    user = require_upload_csrf(req)

    content_type = req.environ.get("CONTENT_TYPE", "")

    if not content_type.lower().startswith("multipart/form-data;"):
        raise ValueError("multipart/form-data required")

    try:
        content_length = int(req.environ.get("CONTENT_LENGTH", ""))
    except (TypeError, ValueError):
        raise ValueError("Content-Length required")

    if content_length <= 0:
        raise ValueError("Empty upload")

    if content_length > MAX_REQUEST_SIZE:
        return json_response(
            {"error": "Upload exceeds 50 MiB limit"},
            "413 Content Too Large",
        )

    upload = parse_pdf_upload(req.environ)

    temp_path = Path(upload["temp_path"])
    storage_name = uuid.uuid4().hex + ".pdf"
    final_path = Path(PDF_DIR) / storage_name

    linked = False

    try:
        with db.transaction() as conn:
            if final_path.exists():
                raise FileExistsError("PDF storage collision")

            os.link(temp_path, final_path)
            linked = True
            temp_path.unlink()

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
                VALUES (%s, %s, NULL, %s, %s, %s, %s, %s)
                """,
                (
                    upload["id"],
                    user["user_id"],
                    upload["filename"],
                    storage_name,
                    upload["media_type"],
                    upload["byte_size"],
                    upload["checksum_sha256"],
                ),
                conn=conn,
            )

    except BaseException:
        if linked:
            final_path.unlink(missing_ok=True)

        temp_path.unlink(missing_ok=True)
        raise

    return json_response(
        {
            "id": upload["id"],
            "url": "/api/pdfs/" + upload["id"],
            "filename": upload["filename"],
            "media_type": upload["media_type"],
            "byte_size": upload["byte_size"],
        },
        "201 Created",
    )


def get_pdf(req, pid):
    user = require_user(req)

    try:
        pdf_id = str(uuid.UUID(pid))
    except (ValueError, TypeError, AttributeError):
        return json_response(
            {"error": "PDF not found"},
            "404 Not Found",
        )

    document = db.query(
        """
        SELECT
            id,
            uploaded_by,
            page_id,
            storage_name,
            media_type,
            byte_size
        FROM pdf_uploads
        WHERE id = %s
        """,
        (pdf_id,),
        one=True,
    )

    if not document:
        return json_response(
            {"error": "PDF not found"},
            "404 Not Found",
        )

    if document["page_id"] is None:
        if str(document["uploaded_by"]) != str(user["user_id"]):
            return json_response(
                {"error": "PDF not found"},
                "404 Not Found",
            )
    else:
        page = db.query(
            "SELECT * FROM pages WHERE id = %s",
            (document["page_id"],),
            one=True,
        )

        if not page or not access.page(user, page):
            return json_response(
                {"error": "PDF not found"},
                "404 Not Found",
            )

    storage_name = document["storage_name"]

    if not isinstance(storage_name, str):
        return json_response(
            {"error": "PDF not found"},
            "404 Not Found",
        )

    if not (
        len(storage_name) == 36
        and storage_name.endswith(".pdf")
        and all(
            char in "0123456789abcdef"
            for char in storage_name[:32]
        )
    ):
        return json_response(
            {"error": "PDF not found"},
            "404 Not Found",
        )

    file_path = Path(PDF_DIR) / storage_name

    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW
        flags |= getattr(os, "O_NONBLOCK", 0)

        fd = os.open(file_path, flags)

        try:
            file_stat = os.fstat(fd)

            if not stat.S_ISREG(file_stat.st_mode):
                raise OSError("PDF is not a regular file")

            if (
                file_stat.st_size <= 0
                or file_stat.st_size != document["byte_size"]
            ):
                return json_response(
                    {"error": "PDF unavailable"},
                    "404 Not Found",
                )

        finally:
            os.close(fd)

    except OSError:
        return json_response(
            {"error": "PDF not found"},
            "404 Not Found",
        )

    return Response(
        b"",
        "200 OK",
        content_type="application/pdf",
        headers=[
            (
                "X-Accel-Redirect",
                "/_protected_pdfs/" + storage_name,
            ),
            ("Content-Disposition", "inline"),
            ("Cache-Control", "private, no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
