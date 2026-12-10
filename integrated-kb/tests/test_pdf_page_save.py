"""Isolated tests for PDF binding during page creation and updates."""

import unittest
import uuid
from contextlib import contextmanager
from unittest.mock import patch, Mock

from app import pdf_links
from app.handlers import pages, history


USER_ID = str(uuid.uuid4())
SPACE_ID = str(uuid.uuid4())
PAGE_ID = str(uuid.uuid4())
PDF_ID = str(uuid.uuid4())

PDF_HTML = f'<p>Document</p><div data-pdf-id="{PDF_ID}"></div>'


class Request:
    user = {"user_id": USER_ID, "roles": []}


class TransactionTracker:
    def __init__(self):
        self.committed = False
        self.rolled_back = False
        self.connection = object()

    @contextmanager
    def transaction(self):
        try:
            yield self.connection
        except BaseException:
            self.rolled_back = True
            raise
        else:
            self.committed = True


class PdfPageSaveTests(unittest.TestCase):

    def setUp(self):
        self.req = Request()
        self.tx = TransactionTracker()

        self.payload = {
            "space_id": SPACE_ID,
            "title": "PDF Article",
            "content": PDF_HTML,
            "labels": [],
        }

        self.page = {
            "id": PAGE_ID,
            "space_id": SPACE_ID,
            "title": "Old title",
            "parent_id": None,
            "current_version": 1,
        }

    def environment(
        self,
        *,
        pdf_error=None,
        creating=False,
    ):
        from contextlib import ExitStack

        stack = ExitStack()

        stack.enter_context(
            patch.object(pages.access, "csrf", return_value=self.payload)
        )
        stack.enter_context(
            patch.object(pages.access, "space", return_value=True)
        )
        stack.enter_context(
            patch.object(pages.access, "page", return_value=True)
        )
        stack.enter_context(
            patch.object(pages.db, "transaction", self.tx.transaction)
        )
        stack.enter_context(
            patch.object(pages, "_page", return_value=self.page)
        )

        query = stack.enter_context(
            patch.object(pages.db, "query", return_value={"id": PAGE_ID})
        )
        execute = stack.enter_context(
            patch.object(pages.db, "execute")
        )
        stack.enter_context(
            patch.object(pages, "_labels")
        )

        video = stack.enter_context(
            patch.object(pages.video_links, "bind_page_videos")
        )

        pdf = stack.enter_context(
            patch.object(
                pages.pdf_import_binding,
                "bind_page_imports",
                side_effect=pdf_error,
            )
        )
        legacy_pdf = stack.enter_context(
            patch.object(
                pdf_links,
                "bind_page_pdfs",
            )
        )
        stack.callback(legacy_pdf.assert_not_called)

        audit = stack.enter_context(
            patch.object(pages.audit, "log")
        )

        return stack, query, execute, video, pdf, audit

    def test_create_page_binds_pdf(self):
        stack, _, _, video, pdf, audit = self.environment(creating=True)

        with stack:
            pages.create_page(self.req)

        pdf.assert_called_once_with(
            self.tx.connection, self.req.user, PAGE_ID, SPACE_ID, PDF_HTML, {}
        )
        video.assert_called_once()
        audit.assert_called_once()
        self.assertTrue(self.tx.committed)
        self.assertFalse(self.tx.rolled_back)

    def test_update_page_binds_pdf(self):
        stack, _, _, video, pdf, audit = self.environment()

        with stack:
            pages.update_page(self.req, PAGE_ID)

        pdf.assert_called_once_with(
            self.tx.connection, self.req.user, PAGE_ID, SPACE_ID, PDF_HTML, {}
        )
        video.assert_called_once()
        audit.assert_called_once()
        self.assertTrue(self.tx.committed)

    def test_html_is_sanitized_before_binding(self):
        self.payload["content"] = (
            f'<div data-pdf-id="{PDF_ID}" onclick="alert(1)"></div>'
        )

        stack, _, _, _, pdf, _ = self.environment(creating=True)

        with stack:
            pages.create_page(self.req)

        bound_html = pdf.call_args.args[4]

        self.assertIn(f'data-pdf-id="{PDF_ID}"', bound_html)
        self.assertNotIn("onclick", bound_html)

    def test_pdf_error_rolls_back_create(self):
        stack, _, _, _, _, audit = self.environment(
            pdf_error=PermissionError("PDF ownership mismatch"),
            creating=True,
        )

        with stack:
            with self.assertRaises(PermissionError):
                pages.create_page(self.req)

        self.assertFalse(self.tx.committed)
        self.assertTrue(self.tx.rolled_back)
        audit.assert_not_called()

    def test_pdf_error_rolls_back_update(self):
        stack, _, _, _, _, audit = self.environment(
            pdf_error=PermissionError("PDF belongs to another page")
        )

        with stack:
            with self.assertRaises(PermissionError):
                pages.update_page(self.req, PAGE_ID)

        self.assertFalse(self.tx.committed)
        self.assertTrue(self.tx.rolled_back)
        audit.assert_not_called()


    def test_create_passes_import_revisions(self):
        import_id = str(uuid.uuid4())
        revisions = {import_id: 3}
        self.payload["pdf_import_revisions"] = revisions

        stack, _, _, _, pdf, audit = self.environment(
            creating=True,
        )

        with stack:
            pages.create_page(self.req)

        pdf.assert_called_once_with(
            self.tx.connection,
            self.req.user,
            PAGE_ID,
            SPACE_ID,
            PDF_HTML,
            revisions,
        )
        audit.assert_called_once()
        self.assertTrue(self.tx.committed)
        self.assertFalse(self.tx.rolled_back)

    def test_create_rejects_invalid_revisions_before_transaction(self):
        self.payload["pdf_import_revisions"] = None

        stack, query, execute, video, pdf, audit = self.environment(
            creating=True,
        )

        with stack:
            with patch.object(
                pages.db,
                "transaction",
                side_effect=AssertionError(
                    "Transaction must not start"
                ),
            ) as transaction:
                with self.assertRaises(ValueError):
                    pages.create_page(self.req)

                transaction.assert_not_called()

        query.assert_not_called()
        execute.assert_not_called()
        video.assert_not_called()
        pdf.assert_not_called()
        audit.assert_not_called()

        self.assertFalse(self.tx.committed)
        self.assertFalse(self.tx.rolled_back)

    def test_create_import_conflict_rolls_back(self):
        conflict = pages.pdf_import_binding.ImportRevisionConflict(
            "Private import conflict details"
        )

        stack, _, _, _, pdf, audit = self.environment(
            creating=True,
            pdf_error=conflict,
        )

        with stack:
            with self.assertRaises(pages.ConflictError) as caught:
                pages.create_page(self.req)

        self.assertEqual(
            caught.exception.code,
            "pdf_import_conflict",
        )
        self.assertEqual(
            str(caught.exception),
            "PDF import has changed or is unavailable",
        )
        self.assertIs(caught.exception.__cause__, conflict)

        pdf.assert_called_once()
        audit.assert_not_called()
        self.assertFalse(self.tx.committed)
        self.assertTrue(self.tx.rolled_back)

    def test_create_binding_validation_error_rolls_back(self):
        stack, _, _, _, pdf, audit = self.environment(
            creating=True,
            pdf_error=ValueError(
                "Expected import revisions mismatch"
            ),
        )

        with stack:
            with self.assertRaisesRegex(
                ValueError,
                "Expected import revisions mismatch",
            ):
                pages.create_page(self.req)

        pdf.assert_called_once()
        audit.assert_not_called()
        self.assertFalse(self.tx.committed)
        self.assertTrue(self.tx.rolled_back)

    def test_create_unexpected_binding_error_rolls_back(self):
        stack, _, _, _, pdf, audit = self.environment(
            creating=True,
            pdf_error=RuntimeError("Unexpected failure"),
        )

        with stack:
            with self.assertRaisesRegex(
                RuntimeError,
                "Unexpected failure",
            ):
                pages.create_page(self.req)

        pdf.assert_called_once()
        audit.assert_not_called()
        self.assertFalse(self.tx.committed)
        self.assertTrue(self.tx.rolled_back)

    def test_create_audit_failure_rolls_back(self):
        stack, _, _, _, pdf, audit = self.environment(
            creating=True,
        )

        audit.side_effect = RuntimeError("Audit failure")

        with stack:
            with self.assertRaisesRegex(
                RuntimeError,
                "Audit failure",
            ):
                pages.create_page(self.req)

        pdf.assert_called_once()
        audit.assert_called_once()
        self.assertFalse(self.tx.committed)
        self.assertTrue(self.tx.rolled_back)



    def test_update_passes_import_revisions(self):
        revisions = {str(uuid.uuid4()): 3}
        self.payload["pdf_import_revisions"] = revisions
        self.payload["expected_version"] = 1

        stack, _, _, _, pdf, audit = self.environment()

        with stack:
            pages.update_page(self.req, PAGE_ID)

        pdf.assert_called_once_with(
            self.tx.connection,
            self.req.user,
            PAGE_ID,
            SPACE_ID,
            PDF_HTML,
            revisions,
        )

        audit.assert_called_once()
        self.assertTrue(self.tx.committed)
        self.assertFalse(self.tx.rolled_back)

    def test_token_bearing_draft_checks_article_version_before_writes(self):
        for version in (None, 2):
            with self.subTest(version=version):
                self.payload['pdf_import_revisions'] = {str(uuid.uuid4()): 3}
                if version is not None:
                    self.payload['expected_version'] = version
                stack, query, execute, video, pdf, audit = self.environment()
                with stack, self.assertRaises(ValueError if version is None else pages.ConflictError) as error:
                    pages.update_page(self.req, PAGE_ID)
                if version is not None:
                    self.assertEqual(error.exception.code, 'article_revision_conflict')
                for effect in (query, execute, video, pdf, audit):
                    effect.assert_not_called()

    def test_update_import_conflict_rolls_back(self):
        conflict = pages.pdf_import_binding.ImportRevisionConflict(
            "Stale import"
        )

        stack, _, _, _, pdf, audit = self.environment(
            pdf_error=conflict,
        )

        with stack:
            with self.assertRaises(pages.ConflictError) as caught:
                pages.update_page(self.req, PAGE_ID)

        self.assertEqual(
            caught.exception.code,
            "pdf_import_conflict",
        )

        pdf.assert_called_once()
        audit.assert_not_called()
        self.assertTrue(self.tx.rolled_back)
        self.assertFalse(self.tx.committed)

    def test_update_invalid_revisions_rejected(self):
        self.payload["pdf_import_revisions"] = None

        stack, query, execute, video, pdf, audit = self.environment()

        with stack:
            with self.assertRaises(ValueError):
                pages.update_page(self.req, PAGE_ID)

        query.assert_not_called()
        execute.assert_not_called()
        video.assert_not_called()
        pdf.assert_not_called()
        audit.assert_not_called()
        self.assertFalse(self.tx.committed)

    def test_restore_uses_permanent_binding(self):
        revision_id = str(uuid.uuid4())

        self.req.user = {
            "user_id": USER_ID,
            "roles": ["admin"],
        }

        revision = {
            "title": "Historical article",
            "content": {"html": PDF_HTML},
            "competency_id": None,
        }

        stack, query, _, video, pdf, audit = self.environment()

        query.return_value = revision

        with stack:
            with patch.object(
                history,
                "_page",
                return_value=self.page,
            ):
                response = history.restore(
                    self.req,
                    PAGE_ID,
                    revision_id,
                )

        self.assertEqual(response.status, "200 OK")

        pdf.assert_called_once_with(
            self.tx.connection,
            self.req.user,
            PAGE_ID,
            SPACE_ID,
            PDF_HTML,
            {},
        )

        video.assert_called_once()
        audit.assert_called_once()
        self.assertTrue(self.tx.committed)

    def test_restore_binding_error_rolls_back(self):
        self.req.user = {
            "user_id": USER_ID,
            "roles": ["admin"],
        }

        stack, query, _, _, pdf, audit = self.environment(
            pdf_error=PermissionError(
                "Import belongs to another page"
            ),
        )

        query.return_value = {
            "title": "Historical article",
            "content": {"html": PDF_HTML},
            "competency_id": None,
        }

        with stack:
            with patch.object(
                history,
                "_page",
                return_value=self.page,
            ):
                with self.assertRaises(PermissionError):
                    history.restore(
                        self.req,
                        PAGE_ID,
                        str(uuid.uuid4()),
                    )

        pdf.assert_called_once()
        audit.assert_not_called()
        self.assertTrue(self.tx.rolled_back)
        self.assertFalse(self.tx.committed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
