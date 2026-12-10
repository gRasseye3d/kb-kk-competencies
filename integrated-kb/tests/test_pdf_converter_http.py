"""PDF import HTTP integration tests without a database."""

import io
import json
import unittest

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

from app.wsgi import application
from app.handlers import pdf_imports as handler


class PDFImportHTTPTests(unittest.TestCase):

    def setUp(self):

        self.import_id = str(uuid4())
        self.pdf_id = str(uuid4())
        self.space_id = str(uuid4())

        self.user = {
            "user_id": str(uuid4()),
            "roles": [],
            "csrf_token": "test-csrf",
        }

        self.path = (
            "/api/pdf-imports/" + self.import_id
        )

        now = datetime.now(timezone.utc)

        self.job = {
            "id": self.import_id,
            "pdf_id": self.pdf_id,
            "space_id": self.space_id,
            "filename": "test.pdf",
            "status": "ready",
            "revision": 2,
            "title": "Test article",
            "page_count": 3,
            "error_code": None,
            "created_at": now,
            "updated_at": now,
            "expires_at": now + timedelta(hours=1),
            "warnings": [],
            "scan_candidates": [],
            "excluded_scan_pages": [],
            "storage_name": "private.pdf",
            "worker_token": str(uuid4()),
            "checksum_sha256": "a" * 64,
        }

    def request(
        self,
        method,
        path,
        *,
        body=b"",
        content_type="application/json",
        query="",
        authenticated=True,
        csrf="test-csrf",
    ):

        environ = {}
        setup_testing_defaults(environ)

        environ.update({
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            "wsgi.url_scheme": "https",
            "HTTP_HOST": "localhost",
            "HTTP_X_CSRF_TOKEN": csrf,
        })

        captured = {}

        def start_response(
            status, headers, exc_info=None
        ):
            captured["status"] = status
            captured["headers"] = dict(headers)
            return lambda data: None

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
                raw = b"".join(response)
            finally:
                response.close()

        status = int(
            captured["status"].split()[0]
        )

        headers = captured["headers"]

        self.assertEqual(
            headers["Cache-Control"], "no-store"
        )

        self.assertEqual(
            headers["X-Content-Type-Options"],
            "nosniff",
        )

        if "application/json" in headers["Content-Type"]:
            data = json.loads(raw)
        else:
            data = raw

        return status, data

    def test_all_routes_require_authentication(self):

        routes = [
            ("POST", "/api/pdf-imports"),
            ("GET", self.path),
            ("GET", self.path + "/preview"),
            ("DELETE", self.path),
            ("POST", self.path + "/review"),
        ]

        for method, path in routes:

            with self.subTest(method=method, path=path):

                status, data = self.request(
                    method,
                    path,
                    authenticated=False,
                )

                self.assertEqual(status, 403)

    def test_status_response(self):

        with patch.object(
            handler.repository,
            "get_owned_import",
            return_value=self.job,
        ), patch.object(
            handler.access,
            "space",
            return_value=True,
        ):

            status, data = self.request(
                "GET", self.path
            )

        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["revision"], 2)
        self.assertTrue(data["preview_available"])

        for key in (
            "storage_name",
            "worker_token",
            "checksum_sha256",
        ):
            self.assertNotIn(key, data)

    def test_preview_response(self):

        html = (
            "<h1>Test article</h1>"
            "<p>Recognized text</p>"
            f'<div data-pdf-id="{self.pdf_id}"></div>'
        )

        with patch.object(
            handler.repository,
            "get_owned_import",
            return_value=self.job,
        ), patch.object(
            handler.access,
            "space",
            return_value=True,
        ), patch.object(
            handler.db,
            "query",
            return_value={"preview_html": html},
        ):

            status, data = self.request(
                "GET",
                self.path + "/preview",
            )

        self.assertEqual(status, 200)
        self.assertEqual(data["html"], html)

        self.assertEqual(
            data["pdf_url"],
            "/api/pdfs/" + self.pdf_id,
        )

    def test_foreign_import_hidden(self):

        with patch.object(
            handler.repository,
            "get_owned_import",
            return_value=None,
        ):

            status, data = self.request(
                "GET", self.path
            )

        self.assertEqual(status, 404)

    def test_invalid_uuid(self):

        status, data = self.request(
            "GET",
            "/api/pdf-imports/invalid-uuid",
        )

        self.assertEqual(status, 404)

    def test_cancellation(self):

        with patch.object(
            handler.repository,
            "cancel_import",
            return_value="cancelled",
        ) as cancel:

            status, data = self.request(
                "DELETE",
                self.path,
                query="revision=2",
            )

            cancel.assert_called_once_with(
                self.import_id,
                self.user,
                2,
            )

        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "cancelled")

    def test_review(self):

        body = json.dumps({
            "revision": 2,
            "confirmed_pages": [1, 3],
        }).encode("utf-8")

        with patch.object(
            handler.repository,
            "review_import",
            return_value="ready",
        ) as review:

            status, data = self.request(
                "POST",
                self.path + "/review",
                body=body,
            )

            review.assert_called_once_with(
                self.import_id,
                self.user,
                2,
                [1, 3],
            )

        self.assertEqual(status, 200)
        self.assertEqual(data["revision"], 3)

        self.assertEqual(
            data["confirmed_pages"], [1, 3]
        )

    def test_invalid_json(self):

        status, data = self.request(
            "POST",
            self.path + "/review",
            body=b'{"revision":',
        )

        self.assertEqual(status, 400)

    def test_duplicate_json_keys(self):

        body = (
            b'{"revision":2,"revision":3,'
            b'"confirmed_pages":[1]}'
        )

        status, data = self.request(
            "POST",
            self.path + "/review",
            body=body,
        )

        self.assertEqual(status, 400)

    def test_invalid_csrf(self):

        routes = [
            ("POST", "/api/pdf-imports"),
            ("DELETE", self.path),
            ("POST", self.path + "/review"),
        ]

        for method, path in routes:

            with self.subTest(method=method):

                status, data = self.request(
                    method,
                    path,
                    csrf="invalid",
                )

                self.assertEqual(status, 403)

    def test_oversized_review(self):

        status, data = self.request(
            "POST",
            self.path + "/review",
            body=b"x" * 8193,
        )

        self.assertEqual(status, 413)

    def test_invalid_review_content_type(self):

        status, data = self.request(
            "POST",
            self.path + "/review",
            body=b"test",
            content_type="text/plain",
        )

        self.assertEqual(status, 415)

    def test_conflict_response(self):

        with patch.object(
            handler.repository,
            "cancel_import",
            return_value="conflict",
        ):

            status, data = self.request(
                "DELETE",
                self.path,
                query="revision=1",
            )

        self.assertEqual(status, 409)

    def test_expired_response(self):

        with patch.object(
            handler.repository,
            "cancel_import",
            return_value="expired",
        ):

            status, data = self.request(
                "DELETE",
                self.path,
                query="revision=2",
            )

        self.assertEqual(status, 410)

    def test_upload_invalid_content_type(self):

        with patch.object(
            handler.access,
            "space",
            return_value=True,
        ):

            status, data = self.request(
                "POST",
                "/api/pdf-imports",
                query="space_id=" + self.space_id,
                body=b"invalid",
                content_type="text/plain",
            )

        self.assertEqual(status, 400)

    def test_unsupported_method(self):

        status, data = self.request(
            "PATCH", self.path
        )

        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
