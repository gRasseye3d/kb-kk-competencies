"""Isolated PDF access-control tests."""

import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.handlers import pdfs


OWNER_ID = str(uuid.uuid4())
OTHER_ID = str(uuid.uuid4())
PDF_ID = str(uuid.uuid4())
PAGE_ID = str(uuid.uuid4())

PDF_BYTES = b"%PDF-1.4\n%%EOF\n"


def request(user_id):
    return SimpleNamespace(
        user={"user_id": user_id},
        headers={},
        environ={},
    )


def document(storage_name, page_id=None):
    return {
        "id": PDF_ID,
        "uploaded_by": OWNER_ID,
        "page_id": page_id,
        "storage_name": storage_name,
        "media_type": "application/pdf",
        "byte_size": len(PDF_BYTES),
    }


def main():
    with tempfile.TemporaryDirectory() as directory:
        storage_name = uuid.uuid4().hex + ".pdf"
        file_path = Path(directory) / storage_name
        file_path.write_bytes(PDF_BYTES)

        print("=== TEST 1: OWNER ACCESS ===")

        with (
            patch.object(pdfs, "PDF_DIR", directory),
            patch.object(
                pdfs.db,
                "query",
                return_value=document(storage_name),
            ),
        ):
            response = pdfs.get_pdf(
                request(OWNER_ID),
                PDF_ID,
            )

        assert response.status == "200 OK"
        assert any(
            key == "X-Accel-Redirect"
            and value == "/_protected_pdfs/" + storage_name
            for key, value in response.headers
        )

        print("PASS: owner can access unattached PDF")

        print("=== TEST 2: OTHER USER DENIED ===")

        with patch.object(
            pdfs.db,
            "query",
            return_value=document(storage_name),
        ):
            response = pdfs.get_pdf(
                request(OTHER_ID),
                PDF_ID,
            )

        assert response.status == "404 Not Found"
        print("PASS: other user denied")

        print("=== TEST 3: PAGE READER ALLOWED ===")

        def readable_query(sql, params, one=False):
            if "FROM pdf_uploads" in sql:
                return document(storage_name, PAGE_ID)
            if "FROM pages" in sql:
                return {"id": PAGE_ID}
            raise AssertionError("Unexpected SQL query")

        with (
            patch.object(pdfs, "PDF_DIR", directory),
            patch.object(
                pdfs.db,
                "query",
                side_effect=readable_query,
            ),
            patch.object(
                pdfs.access,
                "page",
                return_value=True,
            ),
        ):
            response = pdfs.get_pdf(
                request(OTHER_ID),
                PDF_ID,
            )

        assert response.status == "200 OK"
        print("PASS: page reader allowed")

        print("=== TEST 4: PAGE READER DENIED ===")

        with (
            patch.object(
                pdfs.db,
                "query",
                side_effect=readable_query,
            ),
            patch.object(
                pdfs.access,
                "page",
                return_value=False,
            ),
        ):
            response = pdfs.get_pdf(
                request(OTHER_ID),
                PDF_ID,
            )

        assert response.status == "404 Not Found"
        print("PASS: unauthorized page access denied")

        print("=== TEST 5: INVALID STORAGE NAME ===")

        with patch.object(
            pdfs.db,
            "query",
            return_value=document("../invalid.pdf"),
        ):
            response = pdfs.get_pdf(
                request(OWNER_ID),
                PDF_ID,
            )

        assert response.status == "404 Not Found"
        print("PASS: invalid storage name rejected")

        print("=== TEST 6: MISSING FILE ===")

        file_path.unlink()

        with (
            patch.object(pdfs, "PDF_DIR", directory),
            patch.object(
                pdfs.db,
                "query",
                return_value=document(storage_name),
            ),
        ):
            response = pdfs.get_pdf(
                request(OWNER_ID),
                PDF_ID,
            )

        assert response.status == "404 Not Found"
        print("PASS: missing file rejected")

    print("ALL PDF ACCESS TESTS PASSED")


if __name__ == "__main__":
    main()
