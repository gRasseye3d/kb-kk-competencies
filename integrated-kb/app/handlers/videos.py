"""Authenticated video uploads and streaming."""

import uuid

from .. import db, access

from .video_hls import get_hls
from ..video_storage import StorageError
from ..video_storage_io import (
    register_upload,
    original_uri,
)
from ..router import Response
from ..utils import json_response


MAX_VIDEO_SIZE = 500 * 1024 * 1024
MAX_REQUEST_SIZE = MAX_VIDEO_SIZE + 1024 * 1024


def register(router):
    router.route('POST', '/api/videos/upload')(upload_video)
    router.route('GET', '/api/videos/<vid>')(get_video)
    router.route('GET', '/api/videos/<vid>/hls/<filename>')(get_hls)


def require_user(req):
    if not req.user:
        raise PermissionError('Authentication required')
    return req.user


def require_upload_csrf(req):
    user = require_user(req)

    supplied = req.headers.get('x-csrf-token', '')

    if not supplied or supplied != user['csrf_token']:
        raise PermissionError('Invalid CSRF token')

    # Reject cross-origin requests when Origin is present.
    origin = req.headers.get('origin')
    if origin:
        from urllib.parse import urlsplit

        parsed = urlsplit(origin)
        host = req.headers.get('host', '')

        if (
            parsed.scheme != 'https'
            or parsed.netloc != host
        ):
            raise PermissionError('Cross-origin upload denied')

    return user


def upload_video(req):
    user = require_upload_csrf(req)

    content_type = req.environ.get("CONTENT_TYPE", "")

    if not content_type.lower().startswith("multipart/form-data;"):
        raise ValueError("multipart/form-data required")

    try:
        content_length = int(req.environ.get("CONTENT_LENGTH", ""))
    except (ValueError, TypeError):
        raise ValueError("Content-Length required")

    if content_length <= 0:
        raise ValueError("Empty upload")

    if content_length > MAX_REQUEST_SIZE:
        return json_response(
            {"error": "Upload exceeds 500 MiB limit"},
            "413 Content Too Large",
        )

    try:
        upload = register_upload(
            req.environ,
            user["user_id"],
            content_length,
        )
    except (StorageError, OSError):
        return json_response(
            {"error": "Video storage unavailable"},
            "503 Service Unavailable",
        )

    return json_response(
        {
            "id": upload["id"],
            "url": "/api/videos/" + upload["id"],
            "filename": upload["filename"],
            "media_type": upload["media_type"],
            "byte_size": upload["byte_size"],
        },
        "201 Created",
    )


def get_video(req, vid):
    user = require_user(req)

    try:
        video_id = str(uuid.UUID(vid))
    except (ValueError, TypeError):
        return json_response(
            {"error": "Video not found"},
            "404 Not Found",
        )

    video = db.query(
        """
        SELECT
            id,
            uploaded_by,
            page_id,
            storage_name,
            media_type,
            byte_size,
            video_storage_id,
            hls_storage_id
        FROM video_uploads
        WHERE id = %s
        """,
        (video_id,),
        one=True,
    )

    if not video:
        return json_response(
            {"error": "Video not found"},
            "404 Not Found",
        )

    if video["page_id"] is None:
        # Unattached videos are accessible only to their uploader.
        if str(video["uploaded_by"]) != str(user["user_id"]):
            return json_response(
                {"error": "Video not found"},
                "404 Not Found",
            )

    else:
        page = db.query(
            "SELECT * FROM pages WHERE id = %s",
            (video["page_id"],),
            one=True,
        )

        if not page or not access.page(user, page):
            return json_response(
                {"error": "Video not found"},
                "404 Not Found",
            )

    try:
        uri = original_uri(video)
    except (StorageError, OSError, KeyError):
        return json_response(
            {"error": "Video unavailable"},
            "404 Not Found",
        )

    return Response(
        b"",
        "200 OK",
        content_type=video["media_type"],
        headers=[
            ("X-Accel-Redirect", uri),
            ("Content-Disposition", "inline"),
            ("Cache-Control", "private, no-store"),
        ],
    )
