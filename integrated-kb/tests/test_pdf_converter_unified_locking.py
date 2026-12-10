import unittest
from unittest.mock import MagicMock, patch

from app import pdf_import_binding as binding


IMPORT_A = "10000000-0000-4000-8000-000000000001"
IMPORT_B = "10000000-0000-4000-8000-000000000002"

PDF_A = "20000000-0000-4000-8000-000000000001"
PDF_B = "20000000-0000-4000-8000-000000000002"
PDF_C = "20000000-0000-4000-8000-000000000003"
PDF_D = "20000000-0000-4000-8000-000000000004"


class UnifiedPDFLockingTests(unittest.TestCase):

    def setUp(self):
        self.conn = MagicMock()

        self.material_a = {
            "id": IMPORT_A,
            "pdf_id": PDF_C,
            "status": "ready",
            "revision": 3,
        }

        self.material_b = {
            "id": IMPORT_B,
            "pdf_id": PDF_A,
            "status": "ready",
            "revision": 7,
        }

    def assert_lock_query(
        self,
        call,
        table,
        expected_ids,
    ):
        sql = call.args[0]

        self.assertIn(
            f"FROM {table}",
            sql,
        )

        self.assertIn(
            "ORDER BY id",
            sql,
        )

        self.assertIn(
            "FOR UPDATE",
            sql,
        )

        self.assertEqual(
            call.args[1],
            (expected_ids,),
        )

        self.assertIs(
            call.kwargs["conn"],
            self.conn,
        )

    def assert_metadata_query(
        self,
        call,
        expected_ids,
    ):
        sql = call.args[0]

        self.assertIn(
            "FROM pdf_imports",
            sql,
        )

        self.assertIn(
            "JOIN pdf_uploads",
            sql,
        )

        self.assertNotIn(
            "FOR UPDATE",
            sql,
        )

        self.assertEqual(
            call.args[1],
            (expected_ids,),
        )

        self.assertIs(
            call.kwargs["conn"],
            self.conn,
        )

    def assert_no_transaction_control(self):
        self.conn.commit.assert_not_called()
        self.conn.rollback.assert_not_called()
        self.conn.close.assert_not_called()

    def test_ordinary_pdfs_only(self):
        with patch.object(
            binding.db,
            "query",
            return_value=[
                {"id": PDF_A},
                {"id": PDF_B},
            ],
        ) as query:

            result = binding.lock_import_materials(
                self.conn,
                [],
                additional_pdf_ids=[
                    PDF_B,
                    PDF_A,
                ],
            )

        self.assertEqual(result, {})
        self.assertEqual(query.call_count, 1)

        self.assert_lock_query(
            query.call_args,
            "pdf_uploads",
            [PDF_A, PDF_B],
        )

        self.assert_no_transaction_control()

    def test_import_and_ordinary_pdf(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": IMPORT_A,
                        "pdf_id": PDF_C,
                    },
                ],
                [
                    {"id": PDF_A},
                    {"id": PDF_C},
                ],
                [self.material_a],
            ],
        ) as query:

            result = binding.lock_import_materials(
                self.conn,
                [IMPORT_A],
                additional_pdf_ids=[PDF_A],
            )

        self.assertEqual(
            result,
            {IMPORT_A: self.material_a},
        )

        self.assertEqual(query.call_count, 3)

        first, second, third = query.call_args_list

        self.assert_lock_query(
            first,
            "pdf_imports",
            [IMPORT_A],
        )

        self.assert_lock_query(
            second,
            "pdf_uploads",
            [PDF_A, PDF_C],
        )

        self.assert_metadata_query(
            third,
            [IMPORT_A],
        )

        self.assert_no_transaction_control()

    def test_multiple_imports_and_ordinary_pdfs(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": IMPORT_A,
                        "pdf_id": PDF_C,
                    },
                    {
                        "id": IMPORT_B,
                        "pdf_id": PDF_A,
                    },
                ],
                [
                    {"id": PDF_A},
                    {"id": PDF_B},
                    {"id": PDF_C},
                    {"id": PDF_D},
                ],
                [
                    self.material_a,
                    self.material_b,
                ],
            ],
        ) as query:

            result = binding.lock_import_materials(
                self.conn,
                [IMPORT_A, IMPORT_B],
                additional_pdf_ids=[
                    PDF_B,
                    PDF_D,
                ],
            )

        self.assertEqual(
            result,
            {
                IMPORT_A: self.material_a,
                IMPORT_B: self.material_b,
            },
        )

        self.assertEqual(query.call_count, 3)

        first, second, third = query.call_args_list

        self.assert_lock_query(
            first,
            "pdf_imports",
            [IMPORT_A, IMPORT_B],
        )

        self.assert_lock_query(
            second,
            "pdf_uploads",
            [PDF_A, PDF_B, PDF_C, PDF_D],
        )

        self.assert_metadata_query(
            third,
            [IMPORT_A, IMPORT_B],
        )

        self.assert_no_transaction_control()

    def test_reverse_uuid_order(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": IMPORT_A,
                        "pdf_id": PDF_C,
                    },
                    {
                        "id": IMPORT_B,
                        "pdf_id": PDF_A,
                    },
                ],
                [
                    {"id": PDF_A},
                    {"id": PDF_B},
                    {"id": PDF_C},
                    {"id": PDF_D},
                ],
                [
                    self.material_a,
                    self.material_b,
                ],
            ],
        ) as query:

            result = binding.lock_import_materials(
                self.conn,
                [IMPORT_B, IMPORT_A],
                additional_pdf_ids=[
                    PDF_D,
                    PDF_C,
                    PDF_B,
                    PDF_A,
                ],
            )

        self.assertEqual(
            set(result),
            {IMPORT_A, IMPORT_B},
        )

        self.assertEqual(query.call_count, 3)

        first, second, third = query.call_args_list

        self.assert_lock_query(
            first,
            "pdf_imports",
            [IMPORT_A, IMPORT_B],
        )

        self.assert_lock_query(
            second,
            "pdf_uploads",
            [PDF_A, PDF_B, PDF_C, PDF_D],
        )

        self.assert_metadata_query(
            third,
            [IMPORT_A, IMPORT_B],
        )

        self.assert_no_transaction_control()

    def test_duplicate_uuids(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": IMPORT_A,
                        "pdf_id": PDF_C,
                    },
                ],
                [
                    {"id": PDF_A},
                    {"id": PDF_C},
                ],
                [self.material_a],
            ],
        ) as query:

            result = binding.lock_import_materials(
                self.conn,
                [
                    IMPORT_A,
                    IMPORT_A,
                ],
                additional_pdf_ids=[
                    PDF_C,
                    PDF_A,
                    PDF_C,
                    PDF_A,
                ],
            )

        self.assertEqual(
            result,
            {IMPORT_A: self.material_a},
        )

        self.assertEqual(query.call_count, 3)

        first, second, third = query.call_args_list

        self.assert_lock_query(
            first,
            "pdf_imports",
            [IMPORT_A],
        )

        self.assert_lock_query(
            second,
            "pdf_uploads",
            [PDF_A, PDF_C],
        )

        self.assert_metadata_query(
            third,
            [IMPORT_A],
        )

        self.assert_no_transaction_control()

    def test_missing_import_original(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": IMPORT_A,
                        "pdf_id": PDF_C,
                    },
                ],
                [
                    {"id": PDF_A},
                ],
            ],
        ) as query:

            with self.assertRaisesRegex(
                PermissionError,
                "PDF reference not found",
            ):
                binding.lock_import_materials(
                    self.conn,
                    [IMPORT_A],
                    additional_pdf_ids=[PDF_A],
                )

        self.assertEqual(query.call_count, 2)

        first, second = query.call_args_list

        self.assert_lock_query(
            first,
            "pdf_imports",
            [IMPORT_A],
        )

        self.assert_lock_query(
            second,
            "pdf_uploads",
            [PDF_A, PDF_C],
        )

        self.assert_no_transaction_control()

    def test_missing_ordinary_pdf(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": IMPORT_A,
                        "pdf_id": PDF_C,
                    },
                ],
                [
                    {"id": PDF_C},
                ],
            ],
        ) as query:

            with self.assertRaisesRegex(
                PermissionError,
                "PDF reference not found",
            ):
                binding.lock_import_materials(
                    self.conn,
                    [IMPORT_A],
                    additional_pdf_ids=[PDF_A],
                )

        self.assertEqual(query.call_count, 2)

        first, second = query.call_args_list

        self.assert_lock_query(
            first,
            "pdf_imports",
            [IMPORT_A],
        )

        self.assert_lock_query(
            second,
            "pdf_uploads",
            [PDF_A, PDF_C],
        )

        self.assert_no_transaction_control()

    def test_invalid_additional_pdf_uuid(self):
        with patch.object(
            binding.db,
            "query",
        ) as query:

            with self.assertRaises(ValueError):
                binding.lock_import_materials(
                    self.conn,
                    [IMPORT_A],
                    additional_pdf_ids=[
                        PDF_A,
                        "invalid-uuid",
                    ],
                )

        query.assert_not_called()

        self.assert_no_transaction_control()


if __name__ == "__main__":
    unittest.main()
