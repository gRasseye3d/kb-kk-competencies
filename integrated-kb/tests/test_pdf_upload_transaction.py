"""Isolated PDF upload transaction tests."""

import hashlib
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.handlers import pdfs


PDF_BYTES = b"%PDF-1.4\n%%EOF\n"

USER = {
    "user_id": str(uuid.uuid4()),
    "csrf_token": "test-csrf",
}


def make_request():
    return SimpleNamespace(
        user=USER,
        headers={
            "x-csrf-token": "test-csrf",
            "host": "example.test",
        },
        environ={
            "CONTENT_TYPE": "multipart/form-data; boundary=test",
            "CONTENT_LENGTH": "100",
        },
    )


@contextmanager
def fake_transaction():
    yield object()


def make_upload(directory):
    upload_id = str(uuid.uuid4())
    temp_path = Path(directory) / (upload_id + ".upload")
    temp_path.write_bytes(PDF_BYTES)

    return {
        "id": upload_id,
        "temp_path": str(temp_path),
        "filename": "document.pdf",
        "media_type": "application/pdf",
        "byte_size": len(PDF_BYTES),
        "checksum_sha256": hashlib.sha256(PDF_BYTES).hexdigest(),
    }


def test_success(directory):
    print("=== TEST 1: SUCCESSFUL UPLOAD ===")

    upload = make_upload(directory)
    recorded = []

    def fake_execute(sql, params, conn=None):
        recorded.append((sql, params))

    with (
        patch.object(pdfs, "PDF_DIR", directory),
        patch.object(pdfs, "parse_pdf_upload", return_value=upload),
        patch.object(pdfs.db, "transaction", fake_transaction),
        patch.object(pdfs.db, "execute", side_effect=fake_execute),
    ):
        response = pdfs.upload_pdf(make_request())

    assert response.status == "201 Created"
    assert len(recorded) == 1

    sql, params = recorded[0]

    assert "INSERT INTO pdf_uploads" in sql
    assert upload["id"] in params
    assert USER["user_id"] in params
    assert upload["checksum_sha256"] in params
    assert upload["byte_size"] in params

    assert not Path(upload["temp_path"]).exists()

    files = list(Path(directory).glob("*.pdf"))
    assert len(files) == 1
    assert files[0].read_bytes() == PDF_BYTES

    files[0].unlink()

    print("PASS: PDF and metadata saved")


def test_database_failure(directory):
    print("=== TEST 2: DATABASE FAILURE ===")

    upload = make_upload(directory)

    with (
        patch.object(pdfs, "PDF_DIR", directory),
        patch.object(pdfs, "parse_pdf_upload", return_value=upload),
        patch.object(pdfs.db, "transaction", fake_transaction),
        patch.object(
            pdfs.db,
            "execute",
            side_effect=RuntimeError("Simulated database failure"),
        ),
    ):
        try:
            pdfs.upload_pdf(make_request())
        except RuntimeError as exc:
            assert str(exc) == "Simulated database failure"
        else:
            raise AssertionError("Database failure was ignored")

    assert not Path(upload["temp_path"]).exists()
    assert not list(Path(directory).iterdir())

    print("PASS: files cleaned after database failure")


def main():
    with tempfile.TemporaryDirectory() as directory:
        test_success(directory)
        test_database_failure(directory)

        print("=== TEST 3: FINAL CLEANUP ===")

        assert not list(Path(directory).iterdir())

        print("PASS: no temporary or final files remain")

    print("ALL PDF TRANSACTION TESTS PASSED")


if __name__ == "__main__":
    main()
