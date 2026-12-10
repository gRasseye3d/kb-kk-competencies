"""HTTP and filesystem security tests for imported PDF images."""

import io
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

from PIL import Image

from app.handlers import pdf_images as handler
from app.wsgi import application


class PDFImageHTTPTests(unittest.TestCase):

    def setUp(self):

        self.image_id = str(uuid4())

        self.user = {
            "user_id": str(uuid4()),
            "roles": [],
        }

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

        self.storage = Path(self.directory.name)

        self.filename = (
            self.image_id.replace("-", "") + ".png"
        )

        self.file = self.storage / self.filename

        Image.new(
            "RGB",
            (100, 100),
            "white",
        ).save(self.file, format="PNG")

        self.original = self.file.read_bytes()

        self.metadata = {
            "id": self.image_id,
            "storage_name": self.filename,
            "media_type": "image/png",
            "width": 100,
            "height": 100,
            "byte_size": len(self.original),
            "checksum_sha256": "a" * 64,
        }

        self.path = "/api/pdf-images/" + self.image_id

        self.start_patch(
            patch.object(
                handler,
                "PDF_IMAGE_DIR",
                self.storage,
            )
        )

        self.lookup = self.start_patch(
            patch.object(
                handler.pdf_image_repository,
                "get_accessible_image",
                return_value=self.metadata,
            )
        )

    def start_patch(self, patcher):

        result = patcher.start()
        self.addCleanup(patcher.stop)

        return result

    def request(
        self,
        *,
        method="GET",
        path=None,
        authenticated=True,
    ):

        environ = {}
        setup_testing_defaults(environ)

        environ.update({
            "REQUEST_METHOD": method,
            "PATH_INFO": (
                self.path if path is None else path
            ),
            "QUERY_STRING": "",
            "CONTENT_LENGTH": "0",
            "wsgi.input": io.BytesIO(b""),
            "wsgi.url_scheme": "https",
            "HTTP_HOST": "localhost",
        })

        captured = {}

        def start_response(status, headers, exc_info=None):

            captured["status"] = int(
                status.split()[0]
            )

            captured["headers"] = {
                key.lower(): value
                for key, value in headers
            }

        with patch(
            "app.router.current_user",
            return_value=(
                self.user if authenticated else None
            ),
        ):

            response = validator(application)(
                environ,
                start_response,
            )

            try:
                captured["body"] = b"".join(response)
            finally:
                if hasattr(response, "close"):
                    response.close()

        return captured

    def assert_denied(self, result, status=404):

        self.assertEqual(
            result["status"],
            status,
        )

        self.assertNotIn(
            "x-accel-redirect",
            result["headers"],
        )

        self.assertIn(
            "no-store",
            result["headers"].get(
                "cache-control", ""
            ),
        )

    def test_authorized_image(self):

        result = self.request()

        self.assertEqual(result["status"], 200)

        self.assertEqual(
            result["headers"]["x-accel-redirect"],
            "/_protected_pdf_images/" + self.filename,
        )

        self.lookup.assert_called_once_with(
            self.user,
            self.image_id,
        )

    def test_success_security_headers(self):

        result = self.request()
        headers = result["headers"]

        self.assertEqual(result["status"], 200)

        self.assertEqual(
            headers["content-type"],
            "image/png",
        )

        self.assertEqual(
            headers["content-disposition"],
            "inline",
        )

        self.assertIn(
            "no-store",
            headers["cache-control"],
        )

        self.assertEqual(
            headers["x-content-type-options"],
            "nosniff",
        )

    def test_file_transfer_delegated_to_nginx(self):

        result = self.request()

        self.assertEqual(result["status"], 200)
        self.assertEqual(result["body"], b"")

        self.assertEqual(
            self.file.read_bytes(),
            self.original,
        )

    def test_anonymous_denied(self):

        self.assert_denied(
            self.request(authenticated=False),
            status=403,
        )

        self.lookup.assert_not_called()

    def test_inaccessible_image(self):

        self.lookup.return_value = None

        self.assert_denied(self.request())

    def test_invalid_uuid(self):

        self.assert_denied(
            self.request(
                path="/api/pdf-images/invalid"
            )
        )

        self.lookup.assert_not_called()

    def test_unsupported_method(self):

        self.assert_denied(
            self.request(method="POST")
        )

        self.lookup.assert_not_called()

    def test_mismatched_image_identifier(self):

        self.metadata["id"] = str(uuid4())

        self.assert_denied(self.request())

    def test_path_traversal_rejected(self):

        self.metadata["storage_name"] = "../secret.png"

        self.assert_denied(self.request())

    def test_absolute_path_rejected(self):

        self.metadata["storage_name"] = str(self.file)

        self.assert_denied(self.request())

    def test_other_image_filename_rejected(self):

        self.metadata["storage_name"] = (
            uuid4().hex + ".png"
        )

        self.assert_denied(self.request())

    def test_invalid_media_type(self):

        self.metadata["media_type"] = "text/html"

        self.assert_denied(self.request())

    def test_invalid_dimensions(self):

        for width, height in (
            (0, 100),
            (100, 0),
            (-1, 100),
            (4097, 100),
            (100, 4097),
            (4096, 4096),
            (True, 100),
            ("100", 100),
        ):

            with self.subTest(
                width=width,
                height=height,
            ):

                self.metadata["width"] = width
                self.metadata["height"] = height

                self.assert_denied(self.request())

    def test_invalid_byte_size(self):

        for size in (
            0,
            -1,
            104857601,
            True,
            "100",
            None,
        ):

            with self.subTest(size=size):

                self.metadata["byte_size"] = size

                self.assert_denied(self.request())

    def test_missing_metadata_field(self):

        del self.metadata["storage_name"]

        self.assert_denied(self.request())

    def test_missing_file(self):

        self.file.unlink()

        self.assert_denied(self.request())

    def test_truncated_file(self):

        self.file.write_bytes(
            self.original[:-1]
        )

        self.assert_denied(self.request())

    def test_enlarged_file(self):

        self.file.write_bytes(
            self.original + b"extra"
        )

        self.assert_denied(self.request())

    def test_symbolic_link(self):

        target = self.storage / "target.png"
        target.write_bytes(self.original)

        self.file.unlink()
        self.file.symlink_to(target)

        self.assert_denied(self.request())

    def test_broken_symbolic_link(self):

        self.file.unlink()

        self.file.symlink_to(
            self.storage / "missing.png"
        )

        self.assert_denied(self.request())

    def test_directory_instead_of_file(self):

        self.file.unlink()
        self.file.mkdir()

        self.assert_denied(self.request())

    def test_fifo_rejected_without_blocking(self):

        self.file.unlink()

        os.mkfifo(self.file)

        self.assert_denied(self.request())

    def test_symbolic_storage_directory(self):

        alias = self.storage / "alias"
        alias.symlink_to(
            self.storage,
            target_is_directory=True,
        )

        with patch.object(
            handler,
            "PDF_IMAGE_DIR",
            alias,
        ):

            self.assert_denied(self.request())

    def test_missing_storage_directory(self):

        with patch.object(
            handler,
            "PDF_IMAGE_DIR",
            self.storage / "missing",
        ):

            self.assert_denied(self.request())


if __name__ == "__main__":
    unittest.main()
