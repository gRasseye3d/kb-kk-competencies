"""Secure preparation of original PDF files for conversion."""

import hashlib
import os
import re
import stat

from pathlib import Path


PDF_STORAGE_DIR = Path("/srv/kb/uploads/pdfs")

MAX_PDF_SIZE = 50 * 1024 * 1024
COPY_CHUNK_SIZE = 1024 * 1024

STORAGE_NAME = re.compile(r"[0-9a-f]{32}\.pdf")
CHECKSUM = re.compile(r"[0-9a-f]{64}")


class PDFSourceError(Exception):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def prepare_pdf_source(
    job,
    workspace,
    *,
    storage_dir=PDF_STORAGE_DIR,
):
    """Verify and copy an original PDF into a private workspace."""

    storage_name = job.get("storage_name")
    byte_size = job.get("byte_size")
    checksum = job.get("checksum_sha256")
    media_type = job.get("media_type")

    if (
        not isinstance(storage_name, str)
        or not STORAGE_NAME.fullmatch(storage_name)
        or type(byte_size) is not int
        or not 0 < byte_size <= MAX_PDF_SIZE
        or not isinstance(checksum, str)
        or not CHECKSUM.fullmatch(checksum)
        or media_type != "application/pdf"
    ):
        raise PDFSourceError("source_invalid")

    source = Path(storage_dir) / storage_name
    destination = Path(workspace) / "source.pdf"

    flags = (
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
    )

    try:
        descriptor = os.open(source, flags)
    except FileNotFoundError:
        raise PDFSourceError("source_missing") from None
    except OSError:
        raise PDFSourceError("source_invalid") from None

    created = False

    try:
        with os.fdopen(descriptor, "rb") as original:

            info = os.fstat(original.fileno())

            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_size != byte_size
            ):
                raise PDFSourceError("source_invalid")

            digest = hashlib.sha256()
            total = 0
            header = b""

            output_descriptor = os.open(
                destination,
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | os.O_NOFOLLOW,
                0o600,
            )

            created = True

            with os.fdopen(
                output_descriptor, "wb"
            ) as output:

                while True:

                    chunk = original.read(
                        COPY_CHUNK_SIZE
                    )

                    if not chunk:
                        break

                    total += len(chunk)

                    if total > byte_size:
                        raise PDFSourceError(
                            "source_invalid"
                        )

                    if len(header) < 1024:
                        header = (
                            header + chunk
                        )[:1024]

                    digest.update(chunk)
                    output.write(chunk)

                if (
                    total != byte_size
                    or digest.hexdigest() != checksum
                    or b"%PDF-" not in header
                ):
                    raise PDFSourceError(
                        "source_invalid"
                    )

        return destination

    except BaseException:

        if created:
            destination.unlink(missing_ok=True)

        raise
