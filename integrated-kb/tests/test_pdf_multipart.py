"""Isolated tests for PDF multipart uploads."""

import hashlib
import io
import os
import tempfile
from pathlib import Path

import app.pdf_multipart as pdf


def make_request(
    filename="sample.pdf",
    content_type="application/pdf",
    payload=b"",
    field="pdf",
):
    boundary = b"kbkk-pdf-test-boundary"

    body = (
        b"--" + boundary + b"\r\n"
        + b'Content-Disposition: form-data; name="'
        + field.encode("ascii")
        + b'"; filename="'
        + filename.encode("utf-8")
        + b'"\r\n'
        + b"Content-Type: "
        + content_type.encode("ascii")
        + b"\r\n\r\n"
        + payload
        + b"\r\n--" + boundary + b"--\r\n"
    )

    return {
        "CONTENT_TYPE": (
            "multipart/form-data; boundary=kbkk-pdf-test-boundary"
        ),
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }


def expect_rejected(label, request):
    try:
        result = pdf.parse_pdf_upload(request)
    except pdf.PDFUploadError:
        print("PASS:", label)
        return

    if result:
        os.unlink(result["temp_path"])

    raise AssertionError("Invalid upload accepted: " + label)


def main():
    valid_pdf = (
        b"%PDF-1.4\n"
        b"1 0 obj\n"
        b"<< /Type /Catalog >>\n"
        b"endobj\n"
        b"trailer\n"
        b"<< /Root 1 0 R >>\n"
        b"%%EOF\n"
    )

    with tempfile.TemporaryDirectory() as directory:
        pdf.PDF_DIR = directory

        print("=== TEST 1: VALID PDF ===")

        result = pdf.parse_pdf_upload(
            make_request(payload=valid_pdf)
        )

        assert result["filename"] == "sample.pdf"
        assert result["media_type"] == "application/pdf"
        assert result["byte_size"] == len(valid_pdf)
        assert result["checksum_sha256"] == (
            hashlib.sha256(valid_pdf).hexdigest()
        )
        assert Path(result["temp_path"]).read_bytes() == valid_pdf

        os.unlink(result["temp_path"])
        print("PASS: PDF uploaded correctly")

        print("=== TEST 2: INVALID EXTENSION ===")

        expect_rejected(
            "invalid extension",
            make_request(
                filename="sample.exe",
                payload=valid_pdf,
            ),
        )

        print("=== TEST 3: INVALID MIME TYPE ===")

        expect_rejected(
            "invalid MIME",
            make_request(
                content_type="text/plain",
                payload=valid_pdf,
            ),
        )

        print("=== TEST 4: INVALID SIGNATURE ===")

        expect_rejected(
            "invalid signature",
            make_request(payload=b"not a PDF %%EOF"),
        )

        print("=== TEST 5: MISSING EOF ===")

        expect_rejected(
            "missing EOF",
            make_request(payload=b"%PDF-1.4\ninvalid document"),
        )

        print("=== TEST 6: EMPTY PDF ===")

        expect_rejected(
            "empty PDF",
            make_request(payload=b""),
        )

        print("=== TEST 7: WRONG FORM FIELD ===")

        expect_rejected(
            "wrong field",
            make_request(
                field="video",
                payload=valid_pdf,
            ),
        )

        print("=== TEST 8: OVERSIZED PDF ===")

        original_limit = pdf.MAX_PDF_SIZE

        try:
            pdf.MAX_PDF_SIZE = 32

            expect_rejected(
                "oversized PDF",
                make_request(payload=valid_pdf),
            )
        finally:
            pdf.MAX_PDF_SIZE = original_limit

        print("=== TEST 9: TEMPORARY FILE CLEANUP ===")

        remaining = list(Path(directory).iterdir())
        assert not remaining, remaining

        print("PASS: temporary files cleaned up")

    print("ALL PDF MULTIPART TESTS PASSED")


if __name__ == "__main__":
    main()
