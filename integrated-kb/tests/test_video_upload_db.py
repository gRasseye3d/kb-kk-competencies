"""Isolated tests for video upload database integration."""

import io
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from app.handlers import videos
from app import video_storage_io as storage_io
from app.video_storage import StorageRoot
from app.video_storage_registry import StorageLocation



class FakeRequest:
    user = {
        "user_id": "00000000-0000-4000-8000-000000000001",
        "csrf_token": "test-csrf-token",
    }

    headers = {
        "x-csrf-token": "test-csrf-token",
    }

    environ = {
        "CONTENT_TYPE": "multipart/form-data; boundary=test",
        "CONTENT_LENGTH": "100",
        "wsgi.input": io.BytesIO(b""),
    }


@contextmanager
def fake_transaction():
    yield object()


def run_case(directory, database_fails):
    folder = Path(directory)
    content = (
        b"\x00\x00\x00\x18ftypmp42"
        b"\x00\x00\x00\x00mp42isom"
        b"test-video-content"
    )

    crlf = bytes((13, 10))

    body = crlf.join((
        b"--test",
        b'Content-Disposition: form-data; name="video"; filename="test.mp4"',
        b"Content-Type: video/mp4",
        b"",
        content,
        b"--test--",
        b"",
    ))

    assert body.startswith(b"--test" + crlf)
    assert content[4:8] == b"ftyp"

    request = FakeRequest()

    request.environ = {
        "CONTENT_TYPE": "multipart/form-data; boundary=test",
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }

    video_location = StorageLocation(
        "17000000-0000-4000-8000-000000000001",
        "video",
        StorageRoot(
            "legacy_video", "video", folder, True
        ),
        "",
    )

    hls_location = StorageLocation(
        "17000000-0000-4000-8000-000000000002",
        "hls",
        StorageRoot(
            "legacy_hls", "hls", folder, False
        ),
        "",
    )

    def active_location(kind, conn=None):
        if kind == "video":
            return video_location
        if kind == "hls":
            return hls_location
        raise AssertionError(kind)

    calls = []

    def fake_execute(sql, params, conn=None):
        calls.append((sql, params))

        if database_fails:
            raise RuntimeError("Simulated database failure")

        return 1

    with (
        patch.object(
            storage_io,
            "get_active_location",
            side_effect=active_location,
        ),
        patch.object(
            storage_io,
            "lock_storage_settings",
        ),
        patch.object(videos.db, "transaction", fake_transaction),
        patch.object(videos.db, "execute", fake_execute),
    ):
        if database_fails:
            try:
                videos.upload_video(request)
            except RuntimeError as error:
                assert str(error) == "Simulated database failure"
            else:
                raise AssertionError("Database error was not propagated")

            assert not list(folder.iterdir()), (
                "Files remain after database failure"
            )

            print("PASS: database failure removes uploaded files")

        else:
            response = videos.upload_video(request)

            assert response.status == "201 Created"
            data = json.loads(response.body)

            assert data["id"]
            assert data["byte_size"] == len(content)
            assert data["filename"] == "test.mp4"
            assert data["url"] == "/api/videos/" + data["id"]
            assert len(calls) == 1

            files = list(folder.iterdir())
            assert len(files) == 1
            assert files[0].suffix == ".mp4"
            assert files[0].read_bytes() == content
            assert video_location.id in calls[0][1]
            assert hls_location.id in calls[0][1]

            print("PASS: successful upload creates file and DB record")


with tempfile.TemporaryDirectory() as directory:
    run_case(directory, database_fails=False)

with tempfile.TemporaryDirectory() as directory:
    run_case(directory, database_fails=True)

print("VIDEO DATABASE TESTS PASSED")
