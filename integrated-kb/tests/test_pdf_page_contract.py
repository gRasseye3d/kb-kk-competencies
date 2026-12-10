"""HTTP contracts for PDF imports during article saving."""

import io
import json
import unittest

from unittest.mock import patch

from app import wsgi
from app.utils import ConflictError


class PDFPageHTTPContractTests(unittest.TestCase):

    def call_with_error(self, error):
        responses = []

        def start_response(status, headers):
            responses.append((status, dict(headers)))

        environ = {
            "PATH_INFO": "/api/pages",
            "REQUEST_METHOD": "POST",
            "QUERY_STRING": "",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": "2",
            "SERVER_NAME": "localhost",
            "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "HTTP_HOST": "localhost",
            "REMOTE_ADDR": "127.0.0.1",
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(b"{}"),
        }

        with patch.object(
            wsgi.app_router,
            "dispatch",
            side_effect=error,
        ) as dispatch:
            body = b"".join(
                wsgi.application(environ, start_response)
            )

        dispatch.assert_called_once()

        request = dispatch.call_args.args[0]

        self.assertEqual(request.path, "/api/pages")
        self.assertEqual(len(responses), 1)

        status, headers = responses[0]

        self.assertIn(
            "application/json",
            headers.get("Content-Type", ""),
            msg=f"Unexpected response: {status}, {body!r}",
        )

        return status, headers, json.loads(body)

    def test_pdf_conflict_status_and_public_code(self):
        status, _, payload = self.call_with_error(
            ConflictError(
                "PDF import has changed or is unavailable",
                code="pdf_import_conflict",
            )
        )

        self.assertEqual(status, "409 Conflict")

        self.assertEqual(payload, {
            "error": "PDF import has changed or is unavailable",
            "code": "pdf_import_conflict",
        })

    def test_pdf_conflict_does_not_expose_private_details(self):
        status, _, payload = self.call_with_error(
            ConflictError(
                "PDF import has changed or is unavailable",
                code="pdf_import_conflict",
                details={
                    "worker_token": "private-token",
                    "preview_html": "private-content",
                    "revision": 42,
                    "uploaded_by": "private-owner",
                },
            )
        )

        self.assertEqual(status, "409 Conflict")

        self.assertEqual(set(payload), {"error", "code"})

    def test_pdf_conflict_security_headers(self):
        _, headers, _ = self.call_with_error(
            ConflictError(
                "PDF import conflict",
                code="pdf_import_conflict",
            )
        )

        self.assertEqual(
            headers.get("Cache-Control"),
            "no-store",
        )

        self.assertEqual(
            headers.get("X-Content-Type-Options"),
            "nosniff",
        )

        self.assertIn(
            "application/json",
            headers.get("Content-Type", ""),
        )

    def test_unknown_conflict_code_remains_private(self):
        status, _, payload = self.call_with_error(
            ConflictError(
                "State changed",
                code="private_internal_code",
                details={"secret": "private-value"},
            )
        )

        self.assertEqual(status, "409 Conflict")

        self.assertEqual(payload, {
            "error": "State changed",
        })

    def test_existing_public_conflict_codes_preserved(self):
        for code in (
            "due_missing",
            "article_competency_required",
        ):
            with self.subTest(code=code):
                status, _, payload = self.call_with_error(
                    ConflictError(
                        "State changed",
                        code=code,
                    )
                )

                self.assertEqual(status, "409 Conflict")

                self.assertEqual(payload, {
                    "error": "State changed",
                    "code": code,
                })

    def test_validation_error_remains_bad_request(self):
        status, _, payload = self.call_with_error(
            ValueError("Invalid import revision")
        )

        self.assertEqual(status, "400 Bad Request")

        self.assertEqual(payload, {
            "error": "Invalid import revision",
        })

    def test_permission_error_remains_forbidden(self):
        status, _, payload = self.call_with_error(
            PermissionError("Import access denied")
        )

        self.assertEqual(status, "403 Forbidden")

        self.assertEqual(payload, {
            "error": "Import access denied",
        })

    def test_unexpected_error_remains_internal(self):
        with patch.object(
            wsgi.traceback,
            "print_exc",
        ):
            status, _, payload = self.call_with_error(
                RuntimeError("private internal error")
            )

        self.assertEqual(
            status,
            "500 Internal Server Error",
        )

        self.assertEqual(payload, {
            "error": "internal",
        })


if __name__ == "__main__":
    unittest.main(verbosity=2)
