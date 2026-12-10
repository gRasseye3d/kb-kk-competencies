"""Protected delivery of images extracted from imported PDFs."""

import os
import stat

from pathlib import Path

from .. import pdf_image_repository
from ..pdf_import_repository import normalize_uuid
from ..pdf_image_storage import PDF_IMAGE_DIR
from ..router import Response


MAX_IMAGE_SIDE = 4096
MAX_IMAGE_PIXELS = 12_000_000
MAX_IMAGE_BYTES = 100 * 1024 * 1024


def register(router):

    router.route(
        "GET",
        "/api/pdf-images/<image_id>",
    )(get_pdf_image)


def image_not_found():

    return Response(
        b"Not Found",
        status="404 Not Found",
        content_type="text/plain; charset=utf-8",
        headers=[
            ("Cache-Control", "private, no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )


def valid_image_metadata(image, image_id):

    if not isinstance(image, dict):
        return False

    if image.get("id") != image_id:
        return False

    expected_name = image_id.replace("-", "") + ".png"

    if image.get("storage_name") != expected_name:
        return False

    if image.get("media_type") != "image/png":
        return False

    width = image.get("width")
    height = image.get("height")
    byte_size = image.get("byte_size")

    if any(
        type(value) is not int
        for value in (width, height, byte_size)
    ):
        return False

    if not 1 <= width <= MAX_IMAGE_SIDE:
        return False

    if not 1 <= height <= MAX_IMAGE_SIDE:
        return False

    if width * height > MAX_IMAGE_PIXELS:
        return False

    if not 1 <= byte_size <= MAX_IMAGE_BYTES:
        return False

    return True


def valid_image_file(image, *, storage_dir=None):

    directory = Path(
        PDF_IMAGE_DIR
        if storage_dir is None
        else storage_dir
    )

    try:

        directory_fd = os.open(
            directory,
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW,
        )

        try:

            file_fd = os.open(
                image["storage_name"],
                os.O_RDONLY
                | os.O_NOFOLLOW
                | os.O_NONBLOCK,
                dir_fd=directory_fd,
            )

            try:

                metadata = os.fstat(file_fd)

                return (
                    stat.S_ISREG(metadata.st_mode)
                    and metadata.st_size
                    == image["byte_size"]
                )

            finally:
                os.close(file_fd)

        finally:
            os.close(directory_fd)

    except OSError:
        return False


def get_pdf_image(req, image_id):

    if not req.user:
        raise PermissionError("Authentication required")

    try:
        image_id = normalize_uuid(image_id)
    except (ValueError, TypeError):
        return image_not_found()

    image = pdf_image_repository.get_accessible_image(
        req.user,
        image_id,
    )

    if not valid_image_metadata(image, image_id):
        return image_not_found()

    if not valid_image_file(image):
        return image_not_found()

    return Response(
        b"",
        status="200 OK",
        content_type="image/png",
        headers=[
            (
                "X-Accel-Redirect",
                "/_protected_pdf_images/"
                + image["storage_name"],
            ),
            ("Content-Disposition", "inline"),
            ("Cache-Control", "private, no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
