"""Additional security tests for PDF multipart uploads."""

import io
import os
import tempfile
from pathlib import Path

import app.pdf_multipart as pdf


BOUNDARY = b"kbkk-pdf-security-boundary"

VALID_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj\n"
    b"<< /Type /Catalog >>\n"
    b"endobj\n"
    b"trailer\n"
    b"<< /Root 1 0 R >>\n"
    b"%%EOF\n"
)


def make_part(name, filename, content_type, payload):
    return (
        b"--" + BOUNDARY + b"\r\n"
        + b'Content-Disposition: form-data; name="'
        + name
        + b'"; filename="'
        + filename
        + b'"\r\n'
        + b"Content-Type: "
        + content_type
        + b"\r\n\r\n"
        + payload
        + b"\r\n"
    )


def make_request(body, declared_length=None):
    return {
        "CONTENT_TYPE": (
            "multipart/form-data; boundary="
            + BOUNDARY.decode("ascii")
        ),
        "CONTENT_LENGTH": str(
            len(body) if declared_length is None else declared_length
        ),
        "wsgi.input": io.BytesIO(body),
    }


def expect_rejected(label, request):
    try:
        result = pdf.parse_pdf_upload(request)
    except pdf.PDFUploadError:
        print("PASS:", label)
        return

    os.unlink(result["temp_path"])
    raise AssertionError("Accepted invalid request: " + label)


def main():
    with tempfile.TemporaryDirectory() as directory:
        pdf.PDF_DIR = directory

        valid_part = make_part(
            b"pdf",
            b"sample.pdf",
            b"application/pdf",
            VALID_PDF,
        )

        valid_body = valid_part + (
            b"--" + BOUNDARY + b"--\r\n"
        )

        print("=== TEST 1: TRUNCATED REQUEST ===")

        expect_rejected(
            "truncated request",
            make_request(
                valid_body[:-10],
                declared_length=len(valid_body),
            ),
        )

        print("=== TEST 2: MISSING FINAL BOUNDARY ===")

        expect_rejected(
            "missing final boundary",
            make_request(valid_part),
        )

        print("=== TEST 3: MULTIPLE FILES ===")

        two_files = (
            valid_part
            + valid_part
            + b"--" + BOUNDARY + b"--\r\n"
        )

        expect_rejected(
            "multiple files",
            make_request(two_files),
        )

        print("=== TEST 4: WRONG FIELD NAME ===")

        wrong_field = (
            make_part(
                b"document",
                b"sample.pdf",
                b"application/pdf",
                VALID_PDF,
            )
            + b"--" + BOUNDARY + b"--\r\n"
        )

        expect_rejected(
            "wrong field",
            make_request(wrong_field),
        )

        print("=== TEST 5: INVALID FILENAME ===")

        invalid_name = (
            make_part(
                b"pdf",
                b"malicious.exe",
                b"application/pdf",
                VALID_PDF,
            )
            + b"--" + BOUNDARY + b"--\r\n"
        )

        expect_rejected(
            "invalid filename",
            make_request(invalid_name),
        )

        print("=== TEST 6: REQUEST SIZE LIMIT ===")

        expect_rejected(
            "request too large",
            make_request(
                valid_body,
                declared_length=pdf.MAX_PDF_SIZE + 1024 * 1024 + 1,
            ),
        )

        print("=== TEST 7: INVALID CONTENT LENGTH ===")

        request = make_request(valid_body)
        request["CONTENT_LENGTH"] = "invalid"

        expect_rejected(
            "invalid content length",
            request,
        )

        print("=== TEST 8: CLEANUP ===")

        remaining = list(Path(directory).iterdir())
        assert not remaining, remaining

        print("PASS: no temporary files remain")

    print("ALL PDF SECURITY TESTS PASSED")


if __name__ == "__main__":
    main()
