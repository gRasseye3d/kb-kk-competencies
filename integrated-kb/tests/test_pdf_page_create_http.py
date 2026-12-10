"""HTTP integration tests for article creation with PDF imports.

Uses the real WSGI application, router, page handler and transaction
context manager. Database connections and persistence operations
are mocked. No PostgreSQL server is required.
"""

import io
import json
import unittest
import uuid

from contextlib import ExitStack
from unittest.mock import Mock, patch

from app import router, wsgi
from app.handlers import pages


class PDFPageCreateHTTPTests(unittest.TestCase):

    def setUp(self):
        self.user_id = str(uuid.uuid4())
        self.space_id = str(uuid.uuid4())
        self.page_id = str(uuid.uuid4())
        self.pdf_id = str(uuid.uuid4())
        self.import_id = str(uuid.uuid4())

        self.user = {
            "user_id": self.user_id,
            "roles": [],
            "csrf_token": "test-csrf-token",
        }

        self.payload = {
            "csrf": self.user["csrf_token"],
            "space_id": self.space_id,
            "title": "HTTP PDF article",
            "content": "<p>Article text</p>",
            "labels": [],
        }

        self.events = []
        self.connection = Mock(name="database_connection")

        self.connection.commit.side_effect = (
            lambda: self.events.append("commit")
        )
        self.connection.rollback.side_effect = (
            lambda: self.events.append("rollback")
        )
        self.connection.close.side_effect = (
            lambda: self.events.append("close")
        )

        stack = ExitStack()
        self.addCleanup(stack.close)

        def mock(target, name, **kwargs):
            return stack.enter_context(
                patch.object(target, name, **kwargs)
            )

        self.auth = mock(
            router,
            "current_user",
            return_value=self.user,
        )

        self.space = mock(
            pages.access,
            "space",
            return_value=True,
        )

        self.get_conn = mock(
            pages.db,
            "get_conn",
            return_value=self.connection,
        )

        self.query = mock(
            pages.db,
            "query",
            return_value={"id": self.page_id},
        )

        self.execute = mock(
            pages.db,
            "execute",
            return_value=1,
        )

        self.labels = mock(pages, "_labels")

        self.video = mock(
            pages.video_links,
            "bind_page_videos",
        )

        self.binding = mock(
            pages.pdf_import_binding,
            "bind_page_imports",
            side_effect=self.successful_binding,
        )

        self.audit = mock(
            pages.audit,
            "log",
            side_effect=self.successful_audit,
        )

        self.traceback = mock(
            wsgi.traceback,
            "print_exc",
        )

    def successful_binding(self, *args, **kwargs):
        self.events.append("binding")
        return []

    def successful_audit(self, *args, **kwargs):
        self.events.append("audit")

    def fail_binding(self, error):
        def fail(*args, **kwargs):
            self.events.append("binding")
            raise error

        self.binding.side_effect = fail

    def use_pdf_import(self):
        self.payload["content"] = (
            f'<p>Imported text</p>'
            f'<div data-pdf-id="{self.pdf_id}"></div>'
        )

        self.payload["pdf_import_revisions"] = {
            self.import_id: 3,
        }

    def call_api(self, raw=None):
        if raw is None:
            raw = json.dumps(self.payload).encode("utf-8")

        responses = []

        def start_response(status, headers):
            self.events.append("response")
            responses.append((status, dict(headers)))

        environ = {
            "PATH_INFO": "/api/pages",
            "REQUEST_METHOD": "POST",
            "QUERY_STRING": "",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(raw)),
            "SERVER_NAME": "localhost",
            "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "HTTP_HOST": "localhost",
            "REMOTE_ADDR": "127.0.0.1",
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(raw),
        }

        body = b"".join(
            wsgi.application(environ, start_response)
        )

        self.assertEqual(len(responses), 1)

        status, headers = responses[0]

        self.assertIn(
            "application/json",
            headers.get("Content-Type", ""),
            msg=f"{status}: {body!r}",
        )

        self.assertEqual(
            headers.get("Cache-Control"),
            "no-store",
        )

        self.assertEqual(
            headers.get("X-Content-Type-Options"),
            "nosniff",
        )

        return status, json.loads(body)

    def assert_committed(self):
        self.get_conn.assert_called_once_with()
        self.connection.commit.assert_called_once_with()
        self.connection.rollback.assert_not_called()
        self.connection.close.assert_called_once_with()

        self.assertEqual(
            self.events,
            ["binding", "audit", "commit", "close", "response"],
        )

    def assert_rolled_back(self, audit_called=False):
        self.get_conn.assert_called_once_with()
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()

        expected = ["binding"]

        if audit_called:
            expected.append("audit")
            self.audit.assert_called_once()
        else:
            self.audit.assert_not_called()

        expected.extend(["rollback", "close", "response"])

        self.assertEqual(self.events, expected)

    def assert_no_write(self):
        self.get_conn.assert_not_called()
        self.query.assert_not_called()
        self.execute.assert_not_called()
        self.labels.assert_not_called()
        self.video.assert_not_called()
        self.binding.assert_not_called()
        self.audit.assert_not_called()

        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_not_called()
        self.connection.close.assert_not_called()

        self.assertEqual(self.events, ["response"])

    def test_ordinary_article_success(self):
        status, body = self.call_api()

        self.assertEqual(status, "200 OK")
        self.assertEqual(body, {"id": self.page_id, "current_version": 1})

        self.binding.assert_called_once_with(
            self.connection,
            self.user,
            self.page_id,
            self.space_id,
            self.payload["content"],
            {},
        )

        self.assert_committed()

    def test_ordinary_pdf_success(self):
        self.payload["content"] = (
            f'<div data-pdf-id="{self.pdf_id}"></div>'
        )

        status, body = self.call_api()

        self.assertEqual(status, "200 OK")
        self.assertEqual(body, {"id": self.page_id, "current_version": 1})

        self.binding.assert_called_once_with(
            self.connection,
            self.user,
            self.page_id,
            self.space_id,
            self.payload["content"],
            {},
        )

        self.assert_committed()

    def test_import_success(self):
        self.use_pdf_import()

        status, body = self.call_api()

        self.assertEqual(status, "200 OK")
        self.assertEqual(body, {"id": self.page_id, "current_version": 1})

        self.binding.assert_called_once_with(
            self.connection,
            self.user,
            self.page_id,
            self.space_id,
            self.payload["content"],
            {self.import_id: 3},
        )

        self.assert_committed()

    def test_invalid_revision_map(self):
        self.payload["pdf_import_revisions"] = None

        status, body = self.call_api()

        self.assertEqual(status, "400 Bad Request")
        self.assertEqual(set(body), {"error"})
        self.assert_no_write()

    def test_duplicate_json_key(self):
        raw = b'{"csrf":"first","csrf":"second"}'

        status, body = self.call_api(raw)

        self.assertEqual(status, "400 Bad Request")
        self.assertEqual(body, {"error": "Duplicate JSON key"})
        self.assert_no_write()

    def test_invalid_csrf(self):
        self.payload["csrf"] = "invalid-token"

        status, body = self.call_api()

        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(
            body,
            {"error": "Authentication or CSRF required"},
        )

        self.space.assert_not_called()
        self.assert_no_write()

    def test_unauthenticated_request(self):
        self.auth.return_value = None

        status, body = self.call_api()

        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(
            body,
            {"error": "Authentication or CSRF required"},
        )

        self.space.assert_not_called()
        self.assert_no_write()

    def test_space_access_denied(self):
        self.space.return_value = False

        status, body = self.call_api()

        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(
            body,
            {"error": "Space access denied"},
        )

        self.assert_no_write()

    def test_binding_validation_error(self):
        self.use_pdf_import()

        self.fail_binding(
            ValueError("Expected import revisions mismatch")
        )

        status, body = self.call_api()

        self.assertEqual(status, "400 Bad Request")
        self.assertEqual(
            body,
            {"error": "Expected import revisions mismatch"},
        )

        self.assert_rolled_back()

    def test_binding_permission_error(self):
        self.use_pdf_import()

        self.fail_binding(
            PermissionError("Import access denied")
        )

        status, body = self.call_api()

        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(
            body,
            {"error": "Import access denied"},
        )

        self.assert_rolled_back()

    def test_binding_revision_conflict(self):
        self.use_pdf_import()

        self.fail_binding(
            pages.pdf_import_binding.ImportRevisionConflict(
                "private revision details"
            )
        )

        status, body = self.call_api()

        self.assertEqual(status, "409 Conflict")

        self.assertEqual(body, {
            "error": "PDF import has changed or is unavailable",
            "code": "pdf_import_conflict",
        })

        self.assert_rolled_back()

    def test_unexpected_binding_error(self):
        self.use_pdf_import()

        self.fail_binding(
            RuntimeError("private internal binding failure")
        )

        status, body = self.call_api()

        self.assertEqual(status, "500 Internal Server Error")
        self.assertEqual(body, {"error": "internal"})

        self.traceback.assert_called_once()
        self.assert_rolled_back()

    def test_audit_failure_after_binding(self):
        self.use_pdf_import()

        def fail_audit(*args, **kwargs):
            self.events.append("audit")
            raise RuntimeError("private audit failure")

        self.audit.side_effect = fail_audit

        status, body = self.call_api()

        self.assertEqual(status, "500 Internal Server Error")
        self.assertEqual(body, {"error": "internal"})

        self.binding.assert_called_once()
        self.traceback.assert_called_once()

        self.assert_rolled_back(audit_called=True)

    def test_commit_failure_rolls_back(self):
        self.use_pdf_import()

        def fail_commit():
            self.events.append("commit")
            raise RuntimeError("private commit failure")

        self.connection.commit.side_effect = fail_commit

        status, body = self.call_api()

        self.assertEqual(status, "500 Internal Server Error")
        self.assertEqual(body, {"error": "internal"})

        self.connection.commit.assert_called_once_with()
        self.connection.rollback.assert_called_once_with()
        self.connection.close.assert_called_once_with()

        self.assertEqual(self.events, [
            "binding",
            "audit",
            "commit",
            "rollback",
            "close",
            "response",
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
