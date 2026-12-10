"""Unit tests for transactional permanent PDF import binding."""

import unittest

from contextlib import ExitStack
from unittest.mock import MagicMock, Mock, patch

from app import pdf_import_binding as binding


USER_ID = "00000000-0000-4000-8000-000000000001"
PAGE_ID = "00000000-0000-4000-8000-000000000002"
SPACE_ID = "00000000-0000-4000-8000-000000000003"

PDF_ID = "00000000-0000-4000-8000-000000000004"
IMPORT_ID = "00000000-0000-4000-8000-000000000005"

PDF_ID_2 = "00000000-0000-4000-8000-000000000006"
IMPORT_ID_2 = "00000000-0000-4000-8000-000000000007"

USER = {
    "user_id": USER_ID,
    "roles": ["employee"],
}

HTML = f'<div data-pdf-id="{PDF_ID}"></div>'

HTML_TWO = (
    HTML
    + f'<div data-pdf-id="{PDF_ID_2}"></div>'
)


class PermanentPDFBindingTests(unittest.TestCase):

    def setUp(self):
        self.conn = MagicMock()

        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        self.calls = Mock()

        self.resolve = self.mock_function(
            binding,
            "resolve_import_ids",
            [],
        )

        self.lock = self.mock_function(
            binding,
            "lock_import_materials",
            {},
        )

        self.ownership = self.mock_function(
            binding,
            "validate_import_ownership",
            [],
        )

        self.images = self.mock_function(
            binding,
            "load_image_materials",
            {},
        )

        self.preview = self.mock_function(
            binding,
            "validate_preview_materials",
            None,
        )

        self.revisions = self.mock_function(
            binding,
            "validate_import_revisions",
            None,
        )

        self.recheck = self.mock_function(
            binding,
            "recheck_pending_imports",
            None,
        )

        from app import pdf_links

        self.bind_pdfs = self.mock_function(
            pdf_links,
            "bind_page_pdfs",
            None,
        )

        self.query = self.mock_function(
            binding.db,
            "query",
            None,
        )

        self.execute = self.mock_function(
            binding.db,
            "execute",
            None,
        )

    def mock_function(self, module, name, result):
        mocked = self.stack.enter_context(
            patch.object(
                module,
                name,
                return_value=result,
            )
        )

        self.calls.attach_mock(mocked, name)

        return mocked

    def invoke(
        self,
        html=HTML,
        revisions=None,
        *,
        user=USER,
    ):
        if revisions is None:
            revisions = {}

        return binding.bind_page_imports(
            self.conn,
            user,
            PAGE_ID,
            SPACE_ID,
            html,
            revisions,
        )

    def configure_ready(self, revision=3):
        self.resolve.return_value = [IMPORT_ID]

        self.lock.return_value = {
            IMPORT_ID: {
                "id": IMPORT_ID,
                "pdf_id": PDF_ID,
                "status": "ready",
                "revision": revision,
            },
        }

        self.ownership.return_value = [IMPORT_ID]

        self.query.side_effect = [
            {
                "id": IMPORT_ID,
                "revision": revision + 1,
            },
        ]

    def assert_no_transaction_control(self):
        self.conn.commit.assert_not_called()
        self.conn.rollback.assert_not_called()
        self.conn.close.assert_not_called()

    def assert_no_saved_update(self):
        for item in self.query.call_args_list:
            sql = item.args[0]

            self.assertNotIn(
                "UPDATE pdf_imports",
                sql,
            )

    def test_ordinary_article(self):
        result = self.invoke(
            html="<p>Ordinary article</p>",
        )

        self.assertEqual(result, [])

        self.query.assert_not_called()

        self.bind_pdfs.assert_called_once_with(
            self.conn,
            PAGE_ID,
            USER_ID,
            "<p>Ordinary article</p>",
        )

    def test_ordinary_pdf_attachment(self):
        self.assertEqual(self.invoke(), [])

        self.lock.assert_called_once_with(
            self.conn,
            [],
            additional_pdf_ids={PDF_ID},
        )

        self.query.assert_not_called()
        self.bind_pdfs.assert_called_once()
        self.assert_no_saved_update()

    def test_successful_permanent_binding(self):
        self.configure_ready()

        result = self.invoke(
            revisions={IMPORT_ID: 3},
        )

        self.assertEqual(result, [IMPORT_ID])

        self.assertEqual(
            self.query.call_count,
            1,
        )

        update = self.query.call_args_list[0]

        sql = update.args[0]
        params = update.args[1]

        self.assertIn("UPDATE pdf_imports", sql)
        self.assertIn("status = 'saved'", sql)
        self.assertIn("i.status = 'ready'", sql)
        self.assertIn("i.revision = %s", sql)

        self.assertIn(
            "i.expires_at > clock_timestamp()",
            sql,
        )

        self.assertEqual(
            params,
            (
                IMPORT_ID,
                SPACE_ID,
                3,
                USER_ID,
                PAGE_ID,
            ),
        )

        self.assertIs(
            update.kwargs["conn"],
            self.conn,
        )

        self.assertTrue(update.kwargs["one"])

        self.assertEqual(
            [item[0] for item in self.calls.mock_calls],
            [
                "resolve_import_ids",
                "lock_import_materials",
                "validate_import_ownership",
                "validate_import_revisions",
                "load_image_materials",
                "validate_preview_materials",
                "recheck_pending_imports",
                "bind_page_pdfs",
                "query",
            ],
        )

        self.lock.assert_called_once_with(
            self.conn,
            [IMPORT_ID],
            additional_pdf_ids={PDF_ID},
        )

    def test_saved_import_is_not_updated(self):
        self.resolve.return_value = [IMPORT_ID]

        self.lock.return_value = {
            IMPORT_ID: {
                "id": IMPORT_ID,
                "status": "saved",
                "page_id": PAGE_ID,
            },
        }

        self.query.return_value = [
            {"id": PDF_ID},
        ]

        self.assertEqual(self.invoke(), [])

        self.assert_no_saved_update()

    def test_multiple_imports(self):
        self.resolve.return_value = [
            IMPORT_ID,
            IMPORT_ID_2,
        ]

        self.ownership.return_value = [
            IMPORT_ID_2,
            IMPORT_ID,
        ]

        self.lock.return_value = {
            IMPORT_ID: {
                "id": IMPORT_ID,
                "status": "ready",
            },
            IMPORT_ID_2: {
                "id": IMPORT_ID_2,
                "status": "ready",
            },
        }

        self.query.side_effect = [
            {"id": IMPORT_ID, "revision": 4},
            {"id": IMPORT_ID_2, "revision": 8},
        ]

        result = self.invoke(
            html=HTML_TWO,
            revisions={
                IMPORT_ID_2: 7,
                IMPORT_ID: 3,
            },
        )

        self.assertEqual(
            result,
            [IMPORT_ID, IMPORT_ID_2],
        )

        updates = self.query.call_args_list

        self.assertEqual(
            [item.args[1][0] for item in updates],
            [IMPORT_ID, IMPORT_ID_2],
        )

        self.assertEqual(self.query.call_count, 2)

        self.lock.assert_called_once_with(
            self.conn,
            [IMPORT_ID, IMPORT_ID_2],
            additional_pdf_ids={PDF_ID, PDF_ID_2},
        )

    def test_transaction_required(self):
        with self.assertRaises(ValueError):
            binding.bind_page_imports(
                None,
                USER,
                PAGE_ID,
                SPACE_ID,
                HTML,
                {},
            )

        self.resolve.assert_not_called()

    def test_authentication_required(self):
        with self.assertRaises(PermissionError):
            self.invoke(user=None)

        self.resolve.assert_not_called()

    def test_invalid_html(self):
        with self.assertRaises(ValueError):
            self.invoke(html=123)

        self.resolve.assert_not_called()

    def test_invalid_revision_map(self):
        with self.assertRaises(ValueError):
            self.invoke(
                revisions={IMPORT_ID: True},
            )

        self.resolve.assert_not_called()

    def test_ownership_failure_stops_binding(self):
        self.configure_ready()

        self.ownership.side_effect = (
            PermissionError("Ownership mismatch")
        )

        with self.assertRaises(PermissionError):
            self.invoke(
                revisions={IMPORT_ID: 3},
            )

        self.revisions.assert_not_called()
        self.images.assert_not_called()
        self.preview.assert_not_called()
        self.bind_pdfs.assert_not_called()
        self.query.assert_not_called()

    def test_preview_failure_after_revision_check_stops_binding(self):
        self.configure_ready()

        self.preview.side_effect = (
            PermissionError("Image denied")
        )

        with self.assertRaises(PermissionError):
            self.invoke(
                revisions={IMPORT_ID: 3},
            )

        self.assertEqual(
            [item[0] for item in self.calls.mock_calls],
            [
                "resolve_import_ids",
                "lock_import_materials",
                "validate_import_ownership",
                "validate_import_revisions",
                "load_image_materials",
                "validate_preview_materials",
            ],
        )
        self.revisions.assert_called_once_with(
            self.lock.return_value, [IMPORT_ID], {IMPORT_ID: 3},
        )
        self.recheck.assert_not_called()
        self.bind_pdfs.assert_not_called()
        self.query.assert_not_called()
        self.execute.assert_not_called()
        self.assert_no_transaction_control()

    def test_stale_revision_after_ownership_stops_before_preview(self):
        self.configure_ready()

        stale = binding.ImportRevisionConflict("Stale revision")
        self.revisions.side_effect = stale

        with self.assertRaises(
            binding.ImportRevisionConflict
        ) as caught:
            self.invoke(
                revisions={IMPORT_ID: 2},
            )

        self.assertIs(caught.exception, stale)
        self.assertEqual(
            [item[0] for item in self.calls.mock_calls],
            [
                "resolve_import_ids",
                "lock_import_materials",
                "validate_import_ownership",
                "validate_import_revisions",
            ],
        )
        self.ownership.assert_called_once_with(
            self.conn, USER, PAGE_ID, SPACE_ID, self.lock.return_value,
        )
        self.revisions.assert_called_once_with(
            self.lock.return_value, [IMPORT_ID], {IMPORT_ID: 2},
        )
        self.images.assert_not_called()
        self.preview.assert_not_called()
        self.recheck.assert_not_called()
        self.bind_pdfs.assert_not_called()
        self.query.assert_not_called()
        self.execute.assert_not_called()
        self.assert_no_transaction_control()

    def test_missing_original_pdf(self):
        self.configure_ready()

        self.lock.side_effect = PermissionError(
            "PDF reference not found"
        )

        with self.assertRaises(PermissionError):
            self.invoke(
                revisions={IMPORT_ID: 3},
            )

        self.lock.assert_called_once_with(
            self.conn,
            [IMPORT_ID],
            additional_pdf_ids={PDF_ID},
        )

        self.ownership.assert_not_called()
        self.recheck.assert_not_called()
        self.bind_pdfs.assert_not_called()
        self.query.assert_not_called()
        self.assert_no_saved_update()
        self.assert_no_transaction_control()

    def test_final_recheck_failure(self):
        self.configure_ready()

        self.recheck.side_effect = (
            binding.ImportRevisionConflict(
                "Import expired"
            )
        )

        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.invoke(
                revisions={IMPORT_ID: 3},
            )

        self.bind_pdfs.assert_not_called()

        self.assert_no_saved_update()

    def test_attachment_binding_failure(self):
        self.configure_ready()

        self.bind_pdfs.side_effect = (
            PermissionError("PDF access denied")
        )

        with self.assertRaises(PermissionError):
            self.invoke(
                revisions={IMPORT_ID: 3},
            )

        self.assert_no_saved_update()
        self.assert_no_transaction_control()

    def test_saved_update_failure(self):
        self.configure_ready()

        self.query.side_effect = [None]

        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.invoke(
                revisions={IMPORT_ID: 3},
            )

        self.bind_pdfs.assert_called_once()
        self.query.assert_called_once()

        self.assertIn(
            "UPDATE pdf_imports",
            self.query.call_args.args[0],
        )

        self.assert_no_transaction_control()

    def test_revision_overflow(self):
        maximum = binding.MAX_IMPORT_REVISION

        self.configure_ready(
            revision=maximum,
        )

        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.invoke(
                revisions={IMPORT_ID: maximum},
            )

        self.assert_no_saved_update()

        self.assert_no_transaction_control()

    def test_transaction_control_belongs_to_caller(self):
        self.configure_ready()

        self.assertEqual(
            self.invoke(
                revisions={IMPORT_ID: 3},
            ),
            [IMPORT_ID],
        )

        self.assert_no_transaction_control()


if __name__ == "__main__":
    unittest.main()
