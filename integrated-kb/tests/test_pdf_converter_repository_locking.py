import unittest

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app import pdf_import_repository as repository


IMPORT_ID = "10000000-0000-4000-8000-000000000001"
PDF_ID = "20000000-0000-4000-8000-000000000001"
WORKER_TOKEN = "30000000-0000-4000-8000-000000000001"
IMAGE_ID = "40000000-0000-4000-8000-000000000001"


class CompleteImportLockingTests(unittest.TestCase):

    def setUp(self):
        self.conn = MagicMock()

        self.article = SimpleNamespace(
            pdf_id=PDF_ID,
            title="Repository locking test",
            html=f'<div data-pdf-id="{PDF_ID}"></div>',
            page_count=1,
            warnings=[],
            scan_candidates=[],
            images=[],
        )

        self.image = SimpleNamespace(
            id=IMAGE_ID,
            source_filename="a" * 64 + ".png",
            storage_name="b" * 32 + ".png",
            media_type="image/png",
            width=100,
            height=100,
            byte_size=100,
            checksum_sha256="c" * 64,
        )

        self.import_row = {
            "id": IMPORT_ID,
            "pdf_id": PDF_ID,
        }

        self.pdf_row = {
            "id": PDF_ID,
        }

        self.job_row = {
            "id": IMPORT_ID,
        }

        self.transaction_events = []

        self.transaction = patch.object(
            repository.db,
            "transaction",
            side_effect=self.fake_transaction,
        ).start()

        self.query = patch.object(
            repository.db,
            "query",
        ).start()

        self.execute = patch.object(
            repository.db,
            "execute",
            return_value=1,
        ).start()

        self.calls = MagicMock()

        self.calls.attach_mock(
            self.query,
            "query",
        )

        self.calls.attach_mock(
            self.execute,
            "execute",
        )

        self.addCleanup(patch.stopall)

    @contextmanager
    def fake_transaction(self):
        self.transaction_events.append("begin")

        try:
            yield self.conn
        except BaseException:
            self.transaction_events.append("rollback")
            raise
        else:
            self.transaction_events.append("commit")

    def configure_success(self):
        self.query.side_effect = [
            self.import_row,
            self.pdf_row,
            self.job_row,
        ]

    def invoke(self):
        return repository.complete_import(
            IMPORT_ID,
            WORKER_TOKEN,
            self.article,
        )

    def assert_same_connection(self):
        for call in (
            self.query.call_args_list
            + self.execute.call_args_list
        ):
            self.assertIs(
                call.kwargs["conn"],
                self.conn,
            )

    def assert_lock_sequence(self):
        self.assertEqual(
            self.query.call_count,
            3,
        )

        first, second, third = (
            self.query.call_args_list
        )

        self.assertIn(
            "FROM pdf_imports",
            first.args[0],
        )

        self.assertIn(
            "FOR UPDATE",
            first.args[0],
        )

        self.assertEqual(
            first.args[1],
            (IMPORT_ID,),
        )

        self.assertIn(
            "FROM pdf_uploads",
            second.args[0],
        )

        self.assertIn(
            "FOR UPDATE",
            second.args[0],
        )

        self.assertEqual(
            second.args[1],
            (PDF_ID,),
        )

        self.assertIn(
            "JOIN pdf_uploads",
            third.args[0],
        )

        self.assertNotIn(
            "FOR UPDATE",
            third.args[0],
        )

        self.assertEqual(
            third.args[1],
            (
                IMPORT_ID,
                PDF_ID,
                WORKER_TOKEN,
            ),
        )

        for call in (first, second, third):
            self.assertTrue(
                call.kwargs["one"],
            )

        self.assert_same_connection()

    def test_a1_correct_lock_order(self):
        self.configure_success()

        self.assertTrue(self.invoke())

        self.assert_lock_sequence()

        self.assertEqual(
            [call[0] for call in self.calls.mock_calls],
            [
                "query",
                "query",
                "query",
                "execute",
            ],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_a2_missing_import(self):
        self.query.side_effect = [
            None,
        ]

        with self.assertRaises(
            repository.ImportLeaseLostError,
        ):
            self.invoke()

        self.assertEqual(
            self.query.call_count,
            1,
        )

        self.execute.assert_not_called()

        self.assertEqual(
            self.transaction_events,
            ["begin", "rollback"],
        )

    def test_a3_missing_original_pdf(self):
        self.query.side_effect = [
            self.import_row,
            None,
        ]

        with self.assertRaises(
            repository.ImportLeaseLostError,
        ):
            self.invoke()

        self.assertEqual(
            self.query.call_count,
            2,
        )

        self.execute.assert_not_called()

        self.assertEqual(
            self.transaction_events,
            ["begin", "rollback"],
        )

    def test_a4_metadata_read_after_locks(self):
        events = []

        def query_side_effect(sql, params, **kwargs):
            self.assertIs(
                kwargs["conn"],
                self.conn,
            )

            if not events:
                self.assertIn(
                    "FROM pdf_imports",
                    sql,
                )
                self.assertIn("FOR UPDATE", sql)

                events.append("import_locked")

                return self.import_row

            if events == ["import_locked"]:
                self.assertIn(
                    "FROM pdf_uploads",
                    sql,
                )
                self.assertIn("FOR UPDATE", sql)

                events.append("pdf_locked")

                return self.pdf_row

            self.assertEqual(
                events,
                ["import_locked", "pdf_locked"],
            )

            self.assertNotIn(
                "FOR UPDATE",
                sql,
            )

            events.append("metadata_read")

            return self.job_row

        self.query.side_effect = query_side_effect

        self.assertTrue(self.invoke())

        self.assertEqual(
            events,
            [
                "import_locked",
                "pdf_locked",
                "metadata_read",
            ],
        )

        self.assert_lock_sequence()

    def test_a5_expired_import_rejected(self):
        self.query.side_effect = [
            self.import_row,
            self.pdf_row,
            None,
        ]

        with self.assertRaises(
            repository.ImportLeaseLostError,
        ):
            self.invoke()

        self.assert_lock_sequence()

        metadata_sql = (
            self.query.call_args_list[2].args[0]
        )

        self.assertIn(
            "i.expires_at > clock_timestamp()",
            metadata_sql,
        )

        self.execute.assert_not_called()

        self.assertEqual(
            self.transaction_events,
            ["begin", "rollback"],
        )

    def test_a6_successful_completion_with_image(self):
        self.configure_success()

        self.article.images = [
            self.image,
        ]

        self.assertTrue(self.invoke())

        self.assert_lock_sequence()

        self.assertEqual(
            self.execute.call_count,
            2,
        )

        insert, update = (
            self.execute.call_args_list
        )

        self.assertIn(
            "INSERT INTO pdf_import_images",
            insert.args[0],
        )

        self.assertEqual(
            insert.args[1][0],
            IMAGE_ID,
        )

        self.assertEqual(
            insert.args[1][1],
            IMPORT_ID,
        )

        self.assertIn(
            "UPDATE pdf_imports",
            update.args[0],
        )

        self.assertIn(
            "status = 'ready'",
            update.args[0],
        )

        self.assertIn(
            "revision = revision + 1",
            update.args[0],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_a7_worker_lease_lost_before_completion(self):
        self.configure_success()

        self.execute.return_value = 0

        with self.assertRaisesRegex(
            repository.ImportLeaseLostError,
            "Worker lease expired",
        ):
            self.invoke()

        self.assert_lock_sequence()

        self.execute.assert_called_once()

        sql = self.execute.call_args.args[0]

        self.assertIn(
            "worker_token = %s",
            sql,
        )

        self.assertIn(
            "lease_expires_at > clock_timestamp()",
            sql,
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "rollback"],
        )

    def test_a8_image_registration_failure(self):
        self.configure_success()

        self.article.images = [
            self.image,
        ]

        self.execute.return_value = 0

        with self.assertRaisesRegex(
            RuntimeError,
            "Image registration failed",
        ):
            self.invoke()

        self.assert_lock_sequence()

        self.execute.assert_called_once()

        self.assertIn(
            "INSERT INTO pdf_import_images",
            self.execute.call_args.args[0],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "rollback"],
        )



USER_ID = "50000000-0000-4000-8000-000000000001"
SPACE_ID = "60000000-0000-4000-8000-000000000001"


class CancelImportLockingTests(unittest.TestCase):

    def setUp(self):
        from app import access

        self.conn = MagicMock()

        self.user = {
            "user_id": USER_ID,
            "roles": ["admin"],
        }

        self.import_row = {
            "id": IMPORT_ID,
            "pdf_id": PDF_ID,
        }

        self.pdf_row = {
            "id": PDF_ID,
        }

        self.job_row = {
            "id": IMPORT_ID,
            "space_id": SPACE_ID,
            "status": "ready",
            "revision": 3,
            "page_id": None,
            "expired": False,
        }

        self.transaction_events = []

        self.transaction = self.start_patch(
            repository.db,
            "transaction",
            side_effect=self.fake_transaction,
        )

        self.query = self.start_patch(
            repository.db,
            "query",
        )

        self.execute = self.start_patch(
            repository.db,
            "execute",
            return_value=1,
        )

        self.space_access = self.start_patch(
            access,
            "space",
            return_value=True,
        )

        self.calls = MagicMock()

        self.calls.attach_mock(
            self.query,
            "query",
        )

        self.calls.attach_mock(
            self.execute,
            "execute",
        )

        self.calls.attach_mock(
            self.space_access,
            "space_access",
        )

    def start_patch(self, target, attribute, **kwargs):
        patcher = patch.object(
            target,
            attribute,
            **kwargs,
        )

        mocked = patcher.start()

        self.addCleanup(patcher.stop)

        return mocked

    @contextmanager
    def fake_transaction(self):
        self.transaction_events.append("begin")

        try:
            yield self.conn
        except BaseException:
            self.transaction_events.append("rollback")
            raise
        else:
            self.transaction_events.append("commit")

    def configure_success(self):
        self.query.side_effect = [
            self.import_row,
            self.pdf_row,
            self.job_row,
        ]

    def invoke(self, revision=3):
        return repository.cancel_import(
            IMPORT_ID,
            self.user,
            revision,
        )

    def assert_same_connection(self):
        for call in (
            self.query.call_args_list
            + self.execute.call_args_list
            + self.space_access.call_args_list
        ):
            self.assertIs(
                call.kwargs["conn"],
                self.conn,
            )

    def assert_lock_sequence(self):
        self.assertEqual(
            self.query.call_count,
            3,
        )

        first, second, third = (
            self.query.call_args_list
        )

        self.assertIn(
            "FROM pdf_imports",
            first.args[0],
        )

        self.assertIn(
            "FOR UPDATE OF i",
            first.args[0],
        )

        self.assertIn(
            "p.uploaded_by = %s",
            first.args[0],
        )

        self.assertEqual(
            first.args[1],
            (IMPORT_ID, USER_ID),
        )

        self.assertIn(
            "FROM pdf_uploads",
            second.args[0],
        )

        self.assertIn(
            "FOR UPDATE",
            second.args[0],
        )

        self.assertIn(
            "uploaded_by = %s",
            second.args[0],
        )

        self.assertEqual(
            second.args[1],
            (PDF_ID, USER_ID),
        )

        self.assertIn(
            "JOIN pdf_uploads",
            third.args[0],
        )

        self.assertIn(
            "p.uploaded_by = %s",
            third.args[0],
        )

        self.assertNotIn(
            "FOR UPDATE",
            third.args[0],
        )

        self.assertEqual(
            third.args[1],
            (IMPORT_ID, USER_ID),
        )

        for call in (first, second, third):
            self.assertTrue(
                call.kwargs["one"],
            )

        self.assert_same_connection()

    def test_b1_correct_lock_order(self):
        self.configure_success()

        self.assertEqual(
            self.invoke(),
            "cancelled",
        )

        self.assert_lock_sequence()

        self.assertEqual(
            [call[0] for call in self.calls.mock_calls],
            [
                "query",
                "query",
                "query",
                "space_access",
                "execute",
            ],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_b2_missing_import(self):
        self.query.side_effect = [
            None,
        ]

        self.assertEqual(
            self.invoke(),
            "not_found",
        )

        self.assertEqual(
            self.query.call_count,
            1,
        )

        self.space_access.assert_not_called()
        self.execute.assert_not_called()

        self.assert_same_connection()

    def test_b3_missing_original_pdf(self):
        self.query.side_effect = [
            self.import_row,
            None,
        ]

        self.assertEqual(
            self.invoke(),
            "not_found",
        )

        self.assertEqual(
            self.query.call_count,
            2,
        )

        self.space_access.assert_not_called()
        self.execute.assert_not_called()

        self.assert_same_connection()

    def test_b4_metadata_read_after_locks(self):
        events = []

        def query_side_effect(sql, params, **kwargs):
            self.assertIs(
                kwargs["conn"],
                self.conn,
            )

            if not events:
                self.assertIn(
                    "FOR UPDATE OF i",
                    sql,
                )

                events.append("import_locked")

                return self.import_row

            if events == ["import_locked"]:
                self.assertIn(
                    "FROM pdf_uploads",
                    sql,
                )

                self.assertIn(
                    "FOR UPDATE",
                    sql,
                )

                events.append("pdf_locked")

                return self.pdf_row

            self.assertEqual(
                events,
                ["import_locked", "pdf_locked"],
            )

            self.assertNotIn(
                "FOR UPDATE",
                sql,
            )

            events.append("metadata_read")

            return {
                **self.job_row,
                "revision": 4,
            }

        self.query.side_effect = query_side_effect

        self.assertEqual(
            self.invoke(revision=3),
            "conflict",
        )

        self.assertEqual(
            events,
            [
                "import_locked",
                "pdf_locked",
                "metadata_read",
            ],
        )

        self.assert_lock_sequence()

        self.execute.assert_not_called()

    def test_b5_expired_import_rejected(self):
        self.job_row["expired"] = True

        self.configure_success()

        self.assertEqual(
            self.invoke(),
            "expired",
        )

        self.assert_lock_sequence()

        metadata_sql = (
            self.query.call_args_list[2].args[0]
        )

        self.assertIn(
            "i.expires_at <= clock_timestamp()",
            metadata_sql,
        )

        self.execute.assert_not_called()

    def test_b6_successful_cancellation(self):
        self.configure_success()

        self.assertEqual(
            self.invoke(),
            "cancelled",
        )

        self.assert_lock_sequence()

        self.space_access.assert_called_once_with(
            self.user,
            SPACE_ID,
            write=True,
            conn=self.conn,
        )

        self.execute.assert_called_once()

        sql, params = (
            self.execute.call_args.args
        )

        for fragment in (
            "UPDATE pdf_imports",
            "status = 'cancelled'",
            "worker_token = NULL",
            "lease_expires_at = NULL",
            "preview_html = NULL",
            "revision = revision + 1",
            "AND revision = %s",
            "expires_at > clock_timestamp()",
        ):
            self.assertIn(
                fragment,
                sql,
            )

        self.assertEqual(
            params,
            (IMPORT_ID, 3),
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_b7_foreign_owner_rejected(self):
        self.query.side_effect = [
            None,
        ]

        self.assertEqual(
            self.invoke(),
            "not_found",
        )

        self.query.assert_called_once()

        sql, params = (
            self.query.call_args.args
        )

        self.assertIn(
            "p.uploaded_by = %s",
            sql,
        )

        self.assertEqual(
            params,
            (IMPORT_ID, USER_ID),
        )

        self.space_access.assert_not_called()
        self.execute.assert_not_called()

    def test_b8_stale_revision_rejected(self):
        self.configure_success()

        self.assertEqual(
            self.invoke(revision=2),
            "conflict",
        )

        self.assert_lock_sequence()

        self.execute.assert_not_called()

    def test_b9_update_conflict(self):
        self.configure_success()

        self.execute.return_value = 0

        self.assertEqual(
            self.invoke(),
            "conflict",
        )

        self.assert_lock_sequence()

        self.execute.assert_called_once()

        self.assertIn(
            "AND revision = %s",
            self.execute.call_args.args[0],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )



class ReviewImportLockingTests(unittest.TestCase):

    def setUp(self):
        from app import access
        from app import content
        from app import pdf_import_scan_review

        self.conn = MagicMock()

        self.user = {
            "user_id": USER_ID,
            "roles": ["admin"],
        }

        self.html = (
            '<p>Original article text</p>'
            f'<div data-pdf-id="{PDF_ID}"></div>'
        )

        self.updated_html = (
            '<p>Reviewed article text</p>'
            f'<div data-pdf-id="{PDF_ID}"></div>'
        )

        self.import_row = {
            "id": IMPORT_ID,
            "pdf_id": PDF_ID,
        }

        self.pdf_row = {
            "id": PDF_ID,
        }

        self.job_row = {
            "id": IMPORT_ID,
            "pdf_id": PDF_ID,
            "space_id": SPACE_ID,
            "status": "ready",
            "revision": 3,
            "preview_html": self.html,
            "page_count": 2,
            "warnings": [],
            "scan_candidates": [
                {"page_number": 1},
                {"page_number": 2},
            ],
            "excluded_scan_pages": [],
            "page_id": None,
            "expired": False,
        }

        self.transaction_events = []

        self.transaction = self.start_patch(
            repository.db,
            "transaction",
            side_effect=self.fake_transaction,
        )

        self.query = self.start_patch(
            repository.db,
            "query",
        )

        self.execute = self.start_patch(
            repository.db,
            "execute",
            return_value=1,
        )

        self.space_access = self.start_patch(
            access,
            "space",
            return_value=True,
        )

        self.clean = self.start_patch(
            content,
            "clean",
            side_effect=lambda html: html,
        )

        self.exclude = self.start_patch(
            pdf_import_scan_review,
            "exclude_scan_images",
            return_value=self.updated_html,
        )

        self.calls = MagicMock()

        for name in (
            "query",
            "execute",
            "space_access",
            "clean",
            "exclude",
        ):
            self.calls.attach_mock(
                getattr(self, name),
                name,
            )

    def start_patch(self, target, attribute, **kwargs):
        patcher = patch.object(
            target,
            attribute,
            **kwargs,
        )

        mocked = patcher.start()

        self.addCleanup(patcher.stop)

        return mocked

    @contextmanager
    def fake_transaction(self):
        self.transaction_events.append("begin")

        try:
            yield self.conn
        except BaseException:
            self.transaction_events.append("rollback")
            raise
        else:
            self.transaction_events.append("commit")

    def configure_success(self):
        self.query.side_effect = [
            self.import_row,
            self.pdf_row,
            self.job_row,
        ]

    def invoke(self, revision=3, pages=None):
        if pages is None:
            pages = [1]

        return repository.review_import(
            IMPORT_ID,
            self.user,
            revision,
            pages,
        )

    def assert_same_connection(self):
        for call in (
            self.query.call_args_list
            + self.execute.call_args_list
            + self.space_access.call_args_list
        ):
            self.assertIs(
                call.kwargs["conn"],
                self.conn,
            )

    def assert_lock_sequence(self):
        self.assertEqual(
            self.query.call_count,
            3,
        )

        first, second, third = (
            self.query.call_args_list
        )

        self.assertIn(
            "FROM pdf_imports",
            first.args[0],
        )

        self.assertIn(
            "FOR UPDATE OF i",
            first.args[0],
        )

        self.assertIn(
            "p.uploaded_by = %s",
            first.args[0],
        )

        self.assertEqual(
            first.args[1],
            (IMPORT_ID, USER_ID),
        )

        self.assertIn(
            "FROM pdf_uploads",
            second.args[0],
        )

        self.assertIn(
            "FOR UPDATE",
            second.args[0],
        )

        self.assertIn(
            "uploaded_by = %s",
            second.args[0],
        )

        self.assertEqual(
            second.args[1],
            (PDF_ID, USER_ID),
        )

        self.assertIn(
            "JOIN pdf_uploads",
            third.args[0],
        )

        self.assertIn(
            "p.uploaded_by = %s",
            third.args[0],
        )

        self.assertNotIn(
            "FOR UPDATE",
            third.args[0],
        )

        self.assertEqual(
            third.args[1],
            (IMPORT_ID, USER_ID),
        )

        for call in (first, second, third):
            self.assertTrue(
                call.kwargs["one"],
            )

        self.assert_same_connection()

    def assert_no_review_mutation(self):
        self.clean.assert_not_called()
        self.exclude.assert_not_called()
        self.execute.assert_not_called()

    def test_c1_correct_lock_order(self):
        self.configure_success()

        self.assertEqual(
            self.invoke(),
            "ready",
        )

        self.assert_lock_sequence()

        self.assertEqual(
            [call[0] for call in self.calls.mock_calls],
            [
                "query",
                "query",
                "query",
                "space_access",
                "clean",
                "exclude",
                "clean",
                "execute",
            ],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_c2_missing_import(self):
        self.query.side_effect = [
            None,
        ]

        self.assertEqual(
            self.invoke(),
            "not_found",
        )

        self.query.assert_called_once()
        self.space_access.assert_not_called()

        self.assert_no_review_mutation()
        self.assert_same_connection()

    def test_c3_missing_original_pdf(self):
        self.query.side_effect = [
            self.import_row,
            None,
        ]

        self.assertEqual(
            self.invoke(),
            "not_found",
        )

        self.assertEqual(
            self.query.call_count,
            2,
        )

        self.space_access.assert_not_called()

        self.assert_no_review_mutation()
        self.assert_same_connection()

    def test_c4_metadata_read_after_locks(self):
        events = []

        def query_side_effect(sql, params, **kwargs):
            self.assertIs(
                kwargs["conn"],
                self.conn,
            )

            if not events:
                self.assertIn(
                    "FOR UPDATE OF i",
                    sql,
                )

                events.append("import_locked")

                return self.import_row

            if events == ["import_locked"]:
                self.assertIn(
                    "FROM pdf_uploads",
                    sql,
                )

                self.assertIn(
                    "FOR UPDATE",
                    sql,
                )

                events.append("pdf_locked")

                return self.pdf_row

            self.assertEqual(
                events,
                ["import_locked", "pdf_locked"],
            )

            self.assertNotIn(
                "FOR UPDATE",
                sql,
            )

            events.append("metadata_read")

            return {
                **self.job_row,
                "revision": 4,
            }

        self.query.side_effect = query_side_effect

        self.assertEqual(
            self.invoke(revision=3),
            "conflict",
        )

        self.assertEqual(
            events,
            [
                "import_locked",
                "pdf_locked",
                "metadata_read",
            ],
        )

        self.assert_lock_sequence()
        self.assert_no_review_mutation()

    def test_c5_expired_import_rejected(self):
        self.job_row["expired"] = True

        self.configure_success()

        self.assertEqual(
            self.invoke(),
            "expired",
        )

        self.assert_lock_sequence()

        metadata_sql = (
            self.query.call_args_list[2].args[0]
        )

        self.assertIn(
            "i.expires_at <= clock_timestamp()",
            metadata_sql,
        )

        self.assert_no_review_mutation()

    def test_c6_successful_scan_review(self):
        self.configure_success()

        self.assertEqual(
            self.invoke(pages=[1]),
            "ready",
        )

        self.assert_lock_sequence()

        self.space_access.assert_called_once_with(
            self.user,
            SPACE_ID,
            write=True,
            conn=self.conn,
        )

        self.exclude.assert_called_once_with(
            self.html,
            self.job_row["scan_candidates"],
            [1],
            2,
        )

        self.execute.assert_called_once()

        sql, params = (
            self.execute.call_args.args
        )

        for fragment in (
            "UPDATE pdf_imports",
            "preview_html = %s",
            "warnings = %s",
            "scan_candidates = %s",
            "excluded_scan_pages = %s",
            "revision = revision + 1",
            "AND revision = %s",
            "status = 'ready'",
            "expires_at > clock_timestamp()",
        ):
            self.assertIn(
                fragment,
                sql,
            )

        self.assertEqual(
            params[0],
            self.updated_html,
        )

        warnings = params[1].adapted

        self.assertEqual(
            len(warnings),
            1,
        )

        self.assertIn(
            "1",
            warnings[0],
        )

        self.assertEqual(
            params[2].adapted,
            [{"page_number": 2}],
        )

        self.assertEqual(
            params[3].adapted,
            [1],
        )

        self.assertEqual(
            params[4:],
            (IMPORT_ID, 3),
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_c7_foreign_owner_rejected(self):
        self.query.side_effect = [
            None,
        ]

        self.assertEqual(
            self.invoke(),
            "not_found",
        )

        self.query.assert_called_once()

        sql, params = (
            self.query.call_args.args
        )

        self.assertIn(
            "p.uploaded_by = %s",
            sql,
        )

        self.assertEqual(
            params,
            (IMPORT_ID, USER_ID),
        )

        self.space_access.assert_not_called()

        self.assert_no_review_mutation()

    def test_c8_stale_revision_rejected(self):
        self.configure_success()

        self.assertEqual(
            self.invoke(revision=2),
            "conflict",
        )

        self.assert_lock_sequence()
        self.assert_no_review_mutation()

    def test_c9_update_conflict(self):
        self.configure_success()

        self.execute.return_value = 0

        self.assertEqual(
            self.invoke(),
            "conflict",
        )

        self.assert_lock_sequence()

        self.exclude.assert_called_once()
        self.execute.assert_called_once()

        self.assertIn(
            "AND revision = %s",
            self.execute.call_args.args[0],
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )



class ExpirationLockingTests(unittest.TestCase):

    def setUp(self):
        self.conn = MagicMock()

        self.first_id = (
            "10000000-0000-4000-8000-000000000001"
        )

        self.second_id = (
            "10000000-0000-4000-8000-000000000002"
        )

        self.third_id = (
            "10000000-0000-4000-8000-000000000003"
        )

        self.locked_ids = [
            self.first_id,
            self.second_id,
            self.third_id,
        ]

        self.transaction_events = []

        self.transaction = self.start_patch(
            repository.db,
            "transaction",
            side_effect=self.fake_transaction,
        )

        self.query = self.start_patch(
            repository.db,
            "query",
            return_value=[
                {"id": self.first_id},
                {"id": self.second_id},
                {"id": self.third_id},
            ],
        )

        self.execute = self.start_patch(
            repository.db,
            "execute",
            side_effect=[2, 1],
        )

        self.calls = MagicMock()

        self.calls.attach_mock(
            self.query,
            "query",
        )

        self.calls.attach_mock(
            self.execute,
            "execute",
        )

    def start_patch(self, target, attribute, **kwargs):
        patcher = patch.object(
            target,
            attribute,
            **kwargs,
        )

        mocked = patcher.start()

        self.addCleanup(patcher.stop)

        return mocked

    @contextmanager
    def fake_transaction(self):
        self.transaction_events.append("begin")

        try:
            yield self.conn
        except BaseException:
            self.transaction_events.append("rollback")
            raise
        else:
            self.transaction_events.append("commit")

    def invoke(self, own_transaction=False):
        if own_transaction:
            return repository.expire_stale_imports()

        return repository.expire_stale_imports(
            conn=self.conn,
        )

    def assert_same_connection(self):
        for call in (
            self.query.call_args_list
            + self.execute.call_args_list
        ):
            self.assertIs(
                call.kwargs["conn"],
                self.conn,
            )

    def assert_update_ids(self, expected):
        self.assertEqual(
            self.execute.call_count,
            2,
        )

        for call in self.execute.call_args_list:
            self.assertEqual(
                call.args[1],
                (expected,),
            )

        self.assert_same_connection()

    def test_d1_own_transaction(self):
        result = self.invoke(
            own_transaction=True,
        )

        self.assertEqual(
            result,
            {
                "expired": 2,
                "timed_out": 1,
            },
        )

        self.transaction.assert_called_once_with()

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

        self.assert_same_connection()

    def test_d2_external_transaction(self):
        self.invoke()

        self.transaction.assert_not_called()

        self.assertEqual(
            self.transaction_events,
            [],
        )

        self.assert_same_connection()

    def test_d3_ordered_import_locks(self):
        self.invoke()

        self.query.assert_called_once()

        sql = " ".join(
            self.query.call_args.args[0].split()
        )

        self.assertIn(
            "SELECT id FROM pdf_imports",
            sql,
        )

        self.assertIn(
            "ORDER BY id FOR UPDATE",
            sql,
        )

        self.assertNotIn(
            "SKIP LOCKED",
            sql,
        )

        self.assertEqual(
            [call[0] for call in self.calls.mock_calls],
            [
                "query",
                "execute",
                "execute",
            ],
        )

        self.assert_same_connection()

    def test_d4_no_eligible_imports(self):
        self.query.return_value = []

        result = self.invoke(
            own_transaction=True,
        )

        self.assertEqual(
            result,
            {
                "expired": 0,
                "timed_out": 0,
            },
        )

        self.query.assert_called_once()

        self.execute.assert_not_called()

        self.assertEqual(
            self.transaction_events,
            ["begin", "commit"],
        )

    def test_d5_sorted_identifiers(self):
        from uuid import UUID

        self.query.return_value = [
            {"id": UUID(self.third_id)},
            {"id": UUID(self.first_id)},
            {"id": UUID(self.second_id)},
        ]

        self.invoke()

        self.assert_update_ids(
            self.locked_ids,
        )

    def test_d6_duplicate_identifiers_removed(self):
        self.query.return_value = [
            {"id": self.third_id},
            {"id": self.first_id},
            {"id": self.third_id},
            {"id": self.second_id},
            {"id": self.first_id},
        ]

        self.invoke()

        self.assert_update_ids(
            self.locked_ids,
        )

    def test_d7_expired_update_restricted(self):
        self.invoke()

        expired_call = (
            self.execute.call_args_list[0]
        )

        sql, params = expired_call.args

        for fragment in (
            "UPDATE pdf_imports",
            "status = 'expired'",
            "WHERE id = ANY(%s::uuid[])",
            "worker_token = NULL",
            "lease_expires_at = NULL",
            "preview_html = NULL",
            "scan_candidates = '[]'::jsonb",
        ):
            self.assertIn(
                fragment,
                sql,
            )

        self.assertEqual(
            params,
            (self.locked_ids,),
        )

        self.assert_same_connection()

    def test_d8_timeout_update_restricted(self):
        self.invoke()

        timeout_call = (
            self.execute.call_args_list[1]
        )

        sql, params = timeout_call.args

        for fragment in (
            "UPDATE pdf_imports",
            "status = 'failed'",
            "error_code = 'processing_timeout'",
            "WHERE id = ANY(%s::uuid[])",
            "worker_token = NULL",
            "lease_expires_at = NULL",
        ):
            self.assertIn(
                fragment,
                sql,
            )

        self.assertEqual(
            params,
            (self.locked_ids,),
        )

        self.assert_same_connection()

    def test_d9_expiration_guards_preserved(self):
        self.invoke()

        lock_sql = " ".join(
            self.query.call_args.args[0].split()
        )

        expired_sql = " ".join(
            self.execute.call_args_list[0]
            .args[0].split()
        )

        timeout_sql = " ".join(
            self.execute.call_args_list[1]
            .args[0].split()
        )

        eligible_statuses = (
            "status IN ( "
            "'queued', "
            "'processing', "
            "'ready', "
            "'failed', "
            "'cancelled' )"
        )

        for sql in (lock_sql, expired_sql):
            self.assertIn(
                eligible_statuses,
                sql,
            )

            self.assertIn(
                "expires_at <= clock_timestamp()",
                sql,
            )

        for sql in (lock_sql, timeout_sql):
            self.assertIn(
                "status = 'processing'",
                sql,
            )

            self.assertIn(
                "lease_expires_at <= clock_timestamp()",
                sql,
            )

            self.assertIn(
                "expires_at > clock_timestamp()",
                sql,
            )

        self.assertNotIn(
            "'saved'",
            lock_sql,
        )

        self.assertNotIn(
            "'saved'",
            expired_sql,
        )

    def test_d10_revision_updates_preserved(self):
        self.invoke()

        for call in self.execute.call_args_list:
            sql = call.args[0]

            self.assertIn(
                "revision = revision + 1",
                sql,
            )

            self.assertIn(
                "updated_at = clock_timestamp()",
                sql,
            )

    def test_d11_processed_counts(self):
        self.execute.side_effect = [
            1,
            0,
        ]

        result = self.invoke()

        self.assertEqual(
            result,
            {
                "expired": 1,
                "timed_out": 0,
            },
        )

        self.assert_update_ids(
            self.locked_ids,
        )

    def test_d12_sql_error_rolls_back(self):
        import psycopg2

        self.execute.side_effect = [
            2,
            psycopg2.DatabaseError(
                "Simulated timeout update failure"
            ),
        ]

        with self.assertRaisesRegex(
            psycopg2.DatabaseError,
            "Simulated timeout update failure",
        ):
            self.invoke(
                own_transaction=True,
            )

        self.assertEqual(
            self.execute.call_count,
            2,
        )

        self.assertEqual(
            self.transaction_events,
            ["begin", "rollback"],
        )

        self.assert_same_connection()


if __name__ == "__main__":
    unittest.main()
