"""Unit tests for transactional PDF import validation."""

import unittest

from unittest.mock import patch
from uuid import uuid4

from app import access
from app import pdf_import_binding as binding


class PDFImportBindingTests(unittest.TestCase):

    def setUp(self):
        self.conn = object()
        self.user_id = str(uuid4())
        self.space_id = str(uuid4())
        self.page_id = str(uuid4())
        self.import_id = str(uuid4())
        self.pdf_id = str(uuid4())
        self.image_id = str(uuid4())
        self.second_image = str(uuid4())

        self.user = {
            "user_id": self.user_id,
            "roles": [],
        }

        self.page = {
            "id": self.page_id,
            "space_id": self.space_id,
            "created_by": self.user_id,
            "status": "draft",
            "deleted_at": None,
        }

        self.preview_html = (
            f'<img src="/api/pdf-images/{self.image_id}">'
            f'<div data-pdf-id="{self.pdf_id}"></div>'
        )

        self.ready = {
            "id": self.import_id,
            "pdf_id": self.pdf_id,
            "space_id": self.space_id,
            "uploaded_by": self.user_id,
            "status": "ready",
            "revision": 3,
            "page_id": None,
            "expired": False,
            "preview_html": self.preview_html,
        }

    def ownership(self, job):
        with patch.object(
            binding.db, "query", return_value=self.page
        ), patch.object(
            access, "page", return_value=True
        ):
            return binding.validate_import_ownership(
                self.conn,
                self.user,
                self.page_id,
                self.space_id,
                {self.import_id: job},
            )

    def preview(self, images, pdfs=None, job=None):
        if pdfs is None:
            pdfs = {self.pdf_id}

        if job is None:
            job = self.ready

        materials = {
            image_id: {
                "id": image_id,
                "import_id": self.import_id,
            }
            for image_id in images
        }

        binding.validate_preview_materials(
            {self.import_id: job},
            materials,
            pdfs,
            images,
        )

    def revisions(self, revision=3, job=None):
        if job is None:
            job = self.ready

        binding.validate_import_revisions(
            {self.import_id: job},
            [self.import_id],
            {self.import_id: revision},
        )

    def recheck(self, rows):
        with patch.object(
            binding.db, "query", return_value=rows
        ):
            binding.recheck_pending_imports(
                self.conn,
                self.user_id,
                self.space_id,
                {self.import_id: 3},
            )

    def test_normalize_empty_ids(self):
        self.assertEqual(binding.normalize_ids([]), [])

    def test_normalize_duplicate_ids(self):
        self.assertEqual(
            binding.normalize_ids([
                self.image_id,
                self.image_id,
            ]),
            [self.image_id],
        )

    def test_normalize_invalid_ids(self):
        with self.assertRaises(ValueError):
            binding.normalize_ids(["invalid"])

    def test_normalize_deterministic_order(self):
        self.assertEqual(
            binding.normalize_ids([
                self.image_id,
                self.second_image,
            ]),
            sorted([
                self.image_id,
                self.second_image,
            ]),
        )

    def test_empty_metadata_no_queries(self):
        with patch.object(binding.db, "query") as query:
            self.assertEqual(
                binding.load_image_materials(
                    self.conn, []
                ),
                {},
            )
            self.assertEqual(
                binding.resolve_import_ids(
                    self.conn, [], []
                ),
                [],
            )
            self.assertEqual(
                binding.lock_import_materials(
                    self.conn, []
                ),
                {},
            )
            query.assert_not_called()

    def test_unknown_image(self):
        with patch.object(
            binding.db, "query", return_value=[]
        ):
            with self.assertRaises(PermissionError):
                binding.load_image_materials(
                    self.conn, [self.image_id]
                )

    def test_image_metadata(self):
        row = {
            "id": self.image_id,
            "import_id": self.import_id,
        }

        with patch.object(
            binding.db, "query", return_value=[row]
        ):
            self.assertEqual(
                binding.load_image_materials(
                    self.conn, [self.image_id]
                ),
                {self.image_id: row},
            )

    def test_import_resolution_deduplicated(self):
        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [{
                    "id": self.image_id,
                    "import_id": self.import_id,
                }],
                [{"id": self.import_id}],
            ],
        ):
            self.assertEqual(
                binding.resolve_import_ids(
                    self.conn,
                    [self.pdf_id],
                    [self.image_id],
                ),
                [self.import_id],
            )

    def test_ordinary_pdf_resolution(self):
        with patch.object(
            binding.db, "query", return_value=[]
        ):
            self.assertEqual(
                binding.resolve_import_ids(
                    self.conn, [self.pdf_id], []
                ),
                [],
            )

    def test_import_lock_order(self):
        pdf_id = str(self.ready["pdf_id"])

        with patch.object(
            binding.db,
            "query",
            side_effect=[
                [
                    {
                        "id": self.import_id,
                        "pdf_id": pdf_id,
                    },
                ],
                [{"id": pdf_id}],
                [self.ready],
            ],
        ) as query:
            result = binding.lock_import_materials(
                self.conn,
                [self.import_id],
            )

        self.assertEqual(
            result,
            {self.import_id: self.ready},
        )

        self.assertEqual(query.call_count, 3)

        first, second, third = query.call_args_list

        self.assertIn(
            "FROM pdf_imports",
            first.args[0],
        )
        self.assertIn("ORDER BY id", first.args[0])
        self.assertIn("FOR UPDATE", first.args[0])

        self.assertEqual(
            first.args[1],
            ([self.import_id],),
        )

        self.assertIn(
            "FROM pdf_uploads",
            second.args[0],
        )
        self.assertIn("ORDER BY id", second.args[0])
        self.assertIn("FOR UPDATE", second.args[0])

        self.assertEqual(
            second.args[1],
            ([pdf_id],),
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
            ([self.import_id],),
        )

        for call in (first, second, third):
            self.assertIs(
                call.kwargs["conn"],
                self.conn,
            )

    def test_unknown_import(self):
        with patch.object(
            binding.db, "query", return_value=[]
        ):
            with self.assertRaises(PermissionError):
                binding.lock_import_materials(
                    self.conn, [self.import_id]
                )

    def test_own_ready_import(self):
        self.assertEqual(
            self.ownership(self.ready),
            [self.import_id],
        )

    def test_foreign_owner(self):
        with self.assertRaises(PermissionError):
            self.ownership(dict(
                self.ready,
                uploaded_by=str(uuid4()),
            ))

    def test_foreign_space(self):
        with self.assertRaises(PermissionError):
            self.ownership(dict(
                self.ready,
                space_id=str(uuid4()),
            ))

    def test_expired_ready_import(self):
        job = dict(self.ready, expired=True)
        self.assertEqual(self.ownership(job), [self.import_id])
        with self.assertRaises(binding.ImportRevisionConflict):
            self.revisions(job=job)

    def test_unavailable_import_statuses(self):
        for status in (
            "queued",
            "processing",
            "failed",
            "cancelled",
            "expired",
            "unknown",
        ):
            with self.subTest(status=status):
                job = dict(self.ready, status=status)
                self.assertEqual(self.ownership(job), [self.import_id])
                with self.assertRaises(binding.ImportRevisionConflict):
                    self.revisions(job=job)

    def test_bound_ready_import(self):
        with self.assertRaises(PermissionError):
            self.ownership(dict(
                self.ready,
                page_id=self.page_id,
            ))

    def test_saved_same_page(self):
        self.assertEqual(
            self.ownership(dict(
                self.ready,
                status="saved",
                page_id=self.page_id,
                expired=True,
            )),
            [],
        )

    def test_saved_foreign_page(self):
        with self.assertRaises(PermissionError):
            self.ownership(dict(
                self.ready,
                status="saved",
                page_id=str(uuid4()),
            ))

    def test_saved_unbound(self):
        with self.assertRaises(PermissionError):
            self.ownership(dict(
                self.ready,
                status="saved",
                page_id=None,
            ))

    def test_page_write_denied(self):
        with patch.object(
            binding.db, "query", return_value=self.page
        ), patch.object(
            access, "page", return_value=False
        ):
            with self.assertRaises(PermissionError):
                binding.validate_import_ownership(
                    self.conn,
                    self.user,
                    self.page_id,
                    self.space_id,
                    {self.import_id: self.ready},
                )

    def test_preview_image_accepted(self):
        self.preview({self.image_id})

    def test_preview_image_removal(self):
        self.preview(set())

    def test_excluded_image_rejected(self):
        with self.assertRaises(PermissionError):
            self.preview({self.second_image})

    def test_mixed_excluded_images(self):
        with self.assertRaises(PermissionError):
            self.preview({
                self.image_id,
                self.second_image,
            })

    def test_original_pdf_required(self):
        with self.assertRaises(ValueError):
            self.preview(
                {self.image_id},
                pdfs=set(),
            )

    def test_missing_preview(self):
        with self.assertRaises(ValueError):
            self.preview(
                {self.image_id},
                job=dict(
                    self.ready,
                    preview_html=None,
                ),
            )

    def test_foreign_preview_attachment(self):
        with self.assertRaises(ValueError):
            self.preview(
                {self.image_id},
                job=dict(
                    self.ready,
                    preview_html=(
                        f'<div data-pdf-id="{uuid4()}"></div>'
                    ),
                ),
            )

    def test_foreign_image_import(self):
        with self.assertRaises(PermissionError):
            binding.validate_preview_materials(
                {self.import_id: self.ready},
                {
                    self.image_id: {
                        "id": self.image_id,
                        "import_id": str(uuid4()),
                    },
                },
                {self.pdf_id},
                {self.image_id},
            )

    def test_missing_image_metadata(self):
        with self.assertRaises(PermissionError):
            binding.validate_preview_materials(
                {self.import_id: self.ready},
                {},
                {self.pdf_id},
                {self.image_id},
            )

    def test_empty_revision_map(self):
        self.assertEqual(
            binding.normalize_import_revisions({}),
            {},
        )

    def test_invalid_revision_values(self):
        for revision in (
            -1,
            2147483648,
            True,
            False,
            "3",
            3.0,
            None,
            [],
            {},
        ):
            with self.subTest(revision=revision):
                with self.assertRaises(ValueError):
                    binding.normalize_import_revisions({
                        self.import_id: revision,
                    })

    def test_invalid_revision_identifier(self):
        with self.assertRaises(ValueError):
            binding.normalize_import_revisions({
                "invalid": 3,
            })

    def test_current_revision(self):
        self.revisions()

    def test_stale_revision(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.revisions(2)

    def test_future_revision(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.revisions(4)

    def test_missing_revision(self):
        with self.assertRaises(binding.ImportRevisionConflict):
            binding.validate_import_revisions(
                {self.import_id: self.ready},
                [self.import_id],
                {},
            )

    def test_expired_revision(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.revisions(
                job=dict(
                    self.ready,
                    expired=True,
                ),
            )

    def test_saved_import_no_revision(self):
        binding.validate_import_revisions(
            {
                self.import_id: dict(
                    self.ready,
                    status="saved",
                ),
            },
            [],
            {},
        )

    def test_final_recheck_valid(self):
        self.recheck([self.ready])

    def test_final_recheck_missing(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.recheck([])

    def test_final_recheck_expired(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.recheck([
                dict(self.ready, expired=True),
            ])

    def test_final_recheck_revision_changed(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.recheck([
                dict(self.ready, revision=4),
            ])

    def test_final_recheck_owner_changed(self):
        with self.assertRaises(PermissionError):
            self.recheck([
                dict(
                    self.ready,
                    uploaded_by=str(uuid4()),
                ),
            ])

    def test_final_recheck_space_changed(self):
        with self.assertRaises(PermissionError):
            self.recheck([
                dict(
                    self.ready,
                    space_id=str(uuid4()),
                ),
            ])

    def test_final_recheck_status_changed(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.recheck([
                dict(
                    self.ready,
                    status="cancelled",
                ),
            ])

    def test_final_recheck_bound(self):
        with self.assertRaises(
            binding.ImportRevisionConflict
        ):
            self.recheck([
                dict(
                    self.ready,
                    page_id=self.page_id,
                ),
            ])

    def test_final_recheck_empty(self):
        with patch.object(
            binding.db, "query"
        ) as query:
            binding.recheck_pending_imports(
                self.conn,
                self.user_id,
                self.space_id,
                {},
            )
            query.assert_not_called()

    def test_transaction_required(self):
        checks = (
            (binding.load_image_materials, ([],)),
            (binding.resolve_import_ids, ([], [])),
            (binding.lock_import_materials, ([],)),
            (
                binding.validate_import_ownership,
                (
                    self.user,
                    self.page_id,
                    self.space_id,
                    {},
                ),
            ),
            (
                binding.recheck_pending_imports,
                (
                    self.user_id,
                    self.space_id,
                    {},
                ),
            ),
        )

        for function, args in checks:
            with self.subTest(function=function.__name__):
                with self.assertRaises(ValueError):
                    function(None, *args)


if __name__ == "__main__":
    unittest.main()
