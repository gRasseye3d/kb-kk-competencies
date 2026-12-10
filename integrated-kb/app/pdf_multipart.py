"""Streaming multipart PDF upload parser."""

import hashlib
import os
import uuid

from multipart.multipart import MultipartParser, parse_options_header


MAX_PDF_SIZE = 50 * 1024 * 1024
CHUNK_SIZE = 64 * 1024
PDF_DIR = "/srv/kb/uploads/pdfs"


class PDFUploadError(ValueError):
    """Invalid PDF upload."""


def validate_pdf_signature(path):
    """Check basic PDF markers, not full document safety."""

    size = os.path.getsize(path)

    if size < 8:
        raise PDFUploadError("Invalid PDF file")

    with open(path, "rb") as file:
        header = file.read(1024)

        file.seek(max(0, size - 2048))
        trailer = file.read()

    if not header.startswith(b"%PDF-"):
        raise PDFUploadError("Missing PDF signature")

    if b"%%EOF" not in trailer:
        raise PDFUploadError("Missing PDF end marker")


def parse_pdf_upload(environ):
    """Read one PDF field without buffering the entire file."""

    content_type = environ.get("CONTENT_TYPE", "")

    try:
        media_type, params = parse_options_header(
            content_type.encode("latin-1")
        )
    except (UnicodeError, ValueError) as exc:
        raise PDFUploadError("Invalid Content-Type") from exc

    if media_type != b"multipart/form-data":
        raise PDFUploadError("multipart/form-data required")

    boundary = params.get(b"boundary")

    if not boundary or len(boundary) > 200:
        raise PDFUploadError("Invalid multipart boundary")

    try:
        remaining = int(environ.get("CONTENT_LENGTH", ""))
    except (TypeError, ValueError):
        raise PDFUploadError("Content-Length required")

    if remaining <= 0:
        raise PDFUploadError("Empty request")

    if remaining > MAX_PDF_SIZE + 1024 * 1024:
        raise PDFUploadError("Request too large")

    os.makedirs(PDF_DIR, exist_ok=True)

    pdf_id = uuid.uuid4()
    temp_name = f".{pdf_id.hex}.upload"
    temp_path = os.path.join(PDF_DIR, temp_name)

    state = {
        "headers": {},
        "header_field": bytearray(),
        "header_value": bytearray(),
        "header_count": 0,
        "parts": 0,
        "filename": None,
        "size": 0,
        "completed": False,
        "multipart_ended": False,
    }

    checksum = hashlib.sha256()
    output = None

    def on_part_begin():
        state["parts"] += 1

        if state["parts"] != 1:
            raise PDFUploadError("Only one PDF field allowed")

        state["headers"] = {}
        state["header_count"] = 0
        state["header_field"].clear()
        state["header_value"].clear()

    def on_header_field(data, start, end):
        chunk = data[start:end]

        if len(state["header_field"]) + len(chunk) > 100:
            raise PDFUploadError("Multipart header name too large")

        state["header_field"].extend(chunk)

    def on_header_value(data, start, end):
        chunk = data[start:end]

        if len(state["header_value"]) + len(chunk) > 4096:
            raise PDFUploadError("Multipart header value too large")

        state["header_value"].extend(chunk)

    def on_header_end():
        state["header_count"] += 1

        if state["header_count"] > 16:
            raise PDFUploadError("Too many multipart headers")

        field = bytes(state["header_field"]).lower()
        value = bytes(state["header_value"])

        state["headers"][field] = value

        state["header_field"].clear()
        state["header_value"].clear()

    def on_headers_finished():
        nonlocal output

        disposition = state["headers"].get(
            b"content-disposition", b""
        )

        _, options = parse_options_header(disposition)

        if options.get(b"name") != b"pdf":
            raise PDFUploadError("Expected PDF field")

        filename = options.get(b"filename", b"").decode(
            "utf-8", errors="replace"
        )

        filename = os.path.basename(
            filename.replace("\\", "/")
        )

        if (
            not filename
            or len(filename) > 255
            or filename in (".", "..")
            or any(ord(char) < 32 for char in filename)
        ):
            raise PDFUploadError("Invalid filename")

        if not filename.lower().endswith(".pdf"):
            raise PDFUploadError("Only PDF files allowed")

        declared_type = state["headers"].get(
            b"content-type", b""
        ).decode("ascii", errors="replace").lower()

        if declared_type != "application/pdf":
            raise PDFUploadError("Invalid PDF MIME type")

        state["filename"] = filename

        output = open(temp_path, "xb")

    def on_part_data(data, start, end):
        chunk = data[start:end]

        if output is None:
            raise PDFUploadError("PDF file not initialized")

        state["size"] += len(chunk)

        if state["size"] > MAX_PDF_SIZE:
            raise PDFUploadError("PDF exceeds 50 MiB")

        checksum.update(chunk)
        output.write(chunk)

    def on_part_end():
        state["completed"] = True

    def on_end():
        state["multipart_ended"] = True

    callbacks = {
        "on_part_begin": on_part_begin,
        "on_header_field": on_header_field,
        "on_header_value": on_header_value,
        "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data,
        "on_part_end": on_part_end,
        "on_end": on_end,
    }

    try:
        parser = MultipartParser(boundary, callbacks)
        stream = environ["wsgi.input"]

        while remaining:
            chunk = stream.read(min(CHUNK_SIZE, remaining))

            if not chunk:
                raise PDFUploadError("Incomplete request")

            remaining -= len(chunk)
            parser.write(chunk)

        parser.finalize()

        if not state["multipart_ended"]:
            raise PDFUploadError("Incomplete multipart request")

        if not state["completed"] or state["size"] == 0:
            raise PDFUploadError("No PDF uploaded")

        if output is not None:
            output.close()
            output = None

        validate_pdf_signature(temp_path)

        return {
            "id": str(pdf_id),
            "temp_path": temp_path,
            "filename": state["filename"],
            "media_type": "application/pdf",
            "byte_size": state["size"],
            "checksum_sha256": checksum.hexdigest(),
        }

    except BaseException:
        if output is not None:
            output.close()

        if os.path.exists(temp_path):
            os.unlink(temp_path)

        raise
