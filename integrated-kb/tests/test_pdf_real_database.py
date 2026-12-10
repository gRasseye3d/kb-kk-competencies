"""PDF handler integration tests against isolated PostgreSQL."""

import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import db
from app.handlers import pdfs


EXPECTED_DATABASE = os.environ.get("KB_PDF_TEST_DATABASE", "")
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"

USER_ID = str(uuid.uuid4())
CSRF_TOKEN = uuid.uuid4().hex


def verify_database():
    # Never reuse a fixed database that might belong to another deployment.
    from test_pg_testing_integration import guarded_dsn, verify_scratch_cursor
    guarded_dsn()
    if not re.fullmatch(r"kb_it_pdf_[a-z0-9_]+", EXPECTED_DATABASE):
        raise RuntimeError("Explicit disposable KB_PDF_TEST_DATABASE required")
    with db.transaction() as conn:
        with conn.cursor() as cur:
            verify_scratch_cursor(cur)
    result = db.query(
        "SELECT current_database() AS name",
        one=True,
    )
    if result["name"] != EXPECTED_DATABASE:
        raise RuntimeError(
            "UNSAFE DATABASE TARGET: " + str(result["name"])
        )


def make_request():
    return SimpleNamespace(
        user={
            "user_id": USER_ID,
            "csrf_token": CSRF_TOKEN,
        },
        headers={
            "x-csrf-token": CSRF_TOKEN,
            "host": "example.test",
        },
        environ={
            "CONTENT_TYPE": "multipart/form-data; boundary=test",
            "CONTENT_LENGTH": "100",
        },
    )


def make_upload(directory):
    upload_id = str(uuid.uuid4())
    temp_path = Path(directory) / (uuid.uuid4().hex + ".upload")
    temp_path.write_bytes(PDF_BYTES)

    return {
        "id": upload_id,
        "temp_path": str(temp_path),
        "filename": "integration-test.pdf",
        "media_type": "application/pdf",
        "byte_size": len(PDF_BYTES),
        "checksum_sha256": hashlib.sha256(PDF_BYTES).hexdigest(),
    }


def main():
    verify_database()
    print("PASS: isolated database confirmed")

    # Required production user fields, only in the guarded disposable database.
    with db.transaction() as conn:
        db.execute(
            "INSERT INTO users (id,email,username,display_name) VALUES (%s,%s,%s,%s)",
            (USER_ID, USER_ID + "@example.invalid", USER_ID, "PDF integration fixture"),
            conn=conn,
        )

    try:
        with tempfile.TemporaryDirectory() as directory:
            print("=== TEST 1: REAL DATABASE INSERT ===")

            upload = make_upload(directory)

            with (
                patch.object(pdfs, "PDF_DIR", directory),
                patch.object(
                    pdfs,
                    "parse_pdf_upload",
                    return_value=upload,
                ),
            ):
                response = pdfs.upload_pdf(make_request())

            assert response.status == "201 Created"

            record = db.query(
                """SELECT id, uploaded_by, filename,
                          media_type, byte_size, checksum_sha256,
                          storage_name
                   FROM pdf_uploads
                   WHERE id = %s""",
                (upload["id"],),
                one=True,
            )

            assert record is not None
            assert str(record["uploaded_by"]) == USER_ID
            assert record["filename"] == upload["filename"]
            assert record["media_type"] == "application/pdf"
            assert record["byte_size"] == len(PDF_BYTES)
            assert record["checksum_sha256"] == upload["checksum_sha256"]

            final_path = Path(directory) / record["storage_name"]
            assert final_path.read_bytes() == PDF_BYTES
            assert not Path(upload["temp_path"]).exists()

            print("PASS: PDF file and PostgreSQL record created")

            print("=== TEST 2: DATABASE FAILURE CLEANUP ===")

            failed_upload = make_upload(directory)

            # Invalid user ID forces a real foreign-key violation.
            invalid_request = make_request()
            invalid_request.user = {
                "user_id": str(uuid.uuid4()),
                "csrf_token": CSRF_TOKEN,
            }

            with (
                patch.object(pdfs, "PDF_DIR", directory),
                patch.object(
                    pdfs,
                    "parse_pdf_upload",
                    return_value=failed_upload,
                ),
            ):
                try:
                    pdfs.upload_pdf(invalid_request)
                except Exception as exc:
                    # PostgreSQL must reject the missing user.
                    if getattr(exc, "pgcode", None) != "23503":
                        raise
                else:
                    raise AssertionError(
                        "Foreign-key violation was not raised"
                    )

            assert not Path(failed_upload["temp_path"]).exists()
            assert list(Path(directory).glob("*.pdf")) == [final_path]

            count = db.query(
                "SELECT count(*) AS total FROM pdf_uploads",
                one=True,
            )["total"]

            assert count == 1

            print("PASS: failed insert rolled back and file removed")

            print("=== TEST 3: CLEANUP ===")

            db.execute(
                "DELETE FROM pdf_uploads WHERE id = %s",
                (upload["id"],),
            )

            final_path.unlink()

            assert not list(Path(directory).iterdir())

            print("PASS: test PDF record and files removed")

    finally:
        verify_database()

        # Remove only the uniquely identified test user's records.
        db.execute(
            "DELETE FROM pdf_uploads WHERE uploaded_by = %s",
            (USER_ID,),
        )
        db.execute(
            "DELETE FROM users WHERE id = %s",
            (USER_ID,),
        )

    print("ALL PDF REAL DATABASE TESTS PASSED")


if __name__ == "__main__":
    main()
