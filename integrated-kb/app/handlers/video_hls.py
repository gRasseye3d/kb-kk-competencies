"""Authenticated delivery of generated HLS playlists and segments."""

from ..router import Response
from ..video_storage import StorageError
from ..video_storage_io import hls_uri
from ..utils import json_response
from ..video_access import get_accessible_video
from ..video_hls import (
    validate_hls_filename,
)


def get_hls(req, vid, filename):
    """Authorize HLS access and delegate file delivery to Nginx."""
    if not req.user:
        raise PermissionError("Authentication required")

    # Reject invalid names before querying the database.
    if not validate_hls_filename(filename):
        return json_response(
            {"error": "Video not found"},
            "404 Not Found",
        )

    video = get_accessible_video(req.user, vid)

    if not video:
        return json_response(
            {"error": "Video not found"},
            "404 Not Found",
        )

    try:
        uri = hls_uri(video, filename)
    except (StorageError, OSError, KeyError):
        return json_response(
            {"error": "HLS unavailable"},
            "404 Not Found",
        )

    content_type = (
        "application/vnd.apple.mpegurl"
        if filename == "index.m3u8"
        else "video/mp2t"
    )

    return Response(
        b"",
        "200 OK",
        content_type=content_type,
        headers=[
            ("X-Accel-Redirect", uri),
            ("Cache-Control", "private, no-store"),
            ("Content-Disposition", "inline"),
        ],
    )
