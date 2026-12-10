"""Real PostgreSQL tests for durable PDF garbage collection."""

import os
import tempfile
import unittest

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import test_pg_testing_integration as integration
import test_pg_pdf_page_create as fixtures

from app import db
from app import pdf_import_gc as gc
from app import pdf_import_repository as repository


@unittest.skipUnless(
    os.environ.get("DATABASE_URL")
    and os.environ.get("KB_IT_CONCURRENCY") == "1",
    "Requires disposable PostgreSQL",
)
class PDFImportGCPGTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        integration.PublishedTestApiIntegration.setUpClass.__func__(
            cls
        )

    connection = fixtures.PDFPageCreatePGTests.connection

    user_fixture = fixtures.PDFPageCreatePGTests.user_fixture

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.pdf_dir = self.root / "pdfs"
        self.image_dir = self.root / "images"

        self.pdf_dir.mkdir()
        self.image_dir.mkdir()

        self.pdf_patch = patch.object(
            gc, "PDF_DIR", self.pdf_dir
        )

        self.image_patch = patch.object(
            gc, "PDF_IMAGE_DIR", self.image_dir
        )

        self.pdf_patch.start()
        self.image_patch.start()

        self.addCleanup(self.pdf_patch.stop)
        self.addCleanup(self.image_patch.stop)

        self.addCleanup(self.clear_queue)

    def clear_queue(self):

        db.execute("DELETE FROM pdf_import_file_gc")

    def create_import(
        self,
        fixture,
        *,
        status="expired",
        old=True,
        grace=True,
    ):

        pdf_id = str(uuid4())
        import_id = str(uuid4())
        image_id = str(uuid4())

        pdf_name = pdf_id.replace("-", "") + ".pdf"
        image_name = image_id.replace("-", "") + ".png"

        pdf_path = self.pdf_dir / pdf_name
        image_path = self.image_dir / image_name

        pdf_path.write_bytes(b"test PDF")
        image_path.write_bytes(b"test image")

        expiration = "-1 hour" if old else "1 hour"

        updated = "-20 minutes" if grace else "0 seconds"

        with db.transaction() as conn:

            db.execute(
                """
                INSERT INTO pdf_uploads (
                    id, uploaded_by, filename,
                    storage_name, byte_size,
                    checksum_sha256
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    pdf_id,
                    fixture["user_id"],
                    "gc-test.pdf",
                    pdf_name,
                    8,
                    "a" * 64,
                ),
                conn=conn,
            )

            db.execute(
                """
                INSERT INTO pdf_imports (
                    id, pdf_id, space_id,
                    status, revision,
                    title, preview_html, page_count,
                    created_at, updated_at,
                    finished_at, expires_at
                )
                VALUES (
                    %s, %s, %s,
                    %s, 3,
                    'GC test', '<p>Test</p>', 1,
                    now() - interval '2 days',
                    now() + %s::interval,
                    now() - interval '1 hour',
                    now() + %s::interval
                )
                """,
                (
                    import_id,
                    pdf_id,
                    fixture["space_id"],
                    status,
                    updated,
                    expiration,
                ),
                conn=conn,
            )

            db.execute(
                """
                INSERT INTO pdf_import_images (
                    id, import_id,
                    source_filename, storage_name,
                    width, height,
                    byte_size, checksum_sha256
                )
                VALUES (
                    %s, %s, %s, %s,
                    10, 10, 10, %s
                )
                """,
                (
                    image_id,
                    import_id,
                    "b" * 64 + ".png",
                    image_name,
                    "c" * 64,
                ),
                conn=conn,
            )

        return {
            "id": import_id,
            "pdf_id": pdf_id,
            "image_id": image_id,
            "pdf_name": pdf_name,
            "image_name": image_name,
            "pdf_path": pdf_path,
            "image_path": image_path,
        }

    def queue_count(self):

        return db.query(
            "SELECT count(*) AS total FROM pdf_import_file_gc",
            one=True,
        )["total"]

    def assert_preserved(self, item):

        self.assertIsNotNone(
            repository.get_import(item["id"])
        )

        self.assertTrue(item["pdf_path"].is_file())
        self.assertTrue(item["image_path"].is_file())

    def assert_metadata_removed(self, item):

        for table, identifier in (
            ("pdf_imports", item["id"]),
            ("pdf_uploads", item["pdf_id"]),
            ("pdf_import_images", item["image_id"]),
        ):

            row = db.query(
                f"SELECT id FROM {table} WHERE id = %s",
                (identifier,),
                one=True,
            )

            self.assertIsNone(row)

    def test_01_migration_installed(self):

        row = db.query(
            """
            SELECT to_regclass(
                'public.pdf_import_file_gc'
            ) IS NOT NULL AS present
            """,
            one=True,
        )

        self.assertTrue(row["present"])

    def test_02_expired_import_cleanup(self):

        with self.user_fixture() as fixture:

            item = self.create_import(fixture)

            result = gc.run_cleanup()

            self.assertEqual(result["imports"], 1)
            self.assertEqual(result["removed"], 2)

            self.assert_metadata_removed(item)

            self.assertFalse(item["pdf_path"].exists())
            self.assertFalse(item["image_path"].exists())

            self.assertEqual(self.queue_count(), 0)

    def test_03_active_imports_preserved(self):

        with self.user_fixture() as fixture:

            for status in ("queued", "ready"):

                item = self.create_import(
                    fixture,
                    status=status,
                    old=False,
                )

                self.assertFalse(
                    gc.enqueue_one_expired_import()
                )

                self.assert_preserved(item)

            self.assertEqual(self.queue_count(), 0)

    def test_04_saved_import_preserved(self):

        with self.user_fixture() as fixture:

            item = self.create_import(
                fixture,
                status="saved",
            )

            repository.expire_stale_imports()

            result = gc.run_cleanup()

            self.assertEqual(result["imports"], 0)

            self.assert_preserved(item)

            self.assertEqual(
                repository.get_import(item["id"])["status"],
                "saved",
            )

    def test_05_grace_period(self):

        with self.user_fixture() as fixture:

            item = self.create_import(
                fixture,
                grace=False,
            )

            self.assertFalse(
                gc.enqueue_one_expired_import()
            )

            self.assert_preserved(item)

    def test_06_cancelled_and_failed_lifecycle(self):

        with self.user_fixture() as fixture:

            for status in ("cancelled", "failed"):

                item = self.create_import(
                    fixture,
                    status=status,
                )

                self.assertFalse(
                    gc.enqueue_one_expired_import()
                )

                repository.expire_stale_imports()

                self.assertEqual(
                    repository.get_import(item["id"])["status"],
                    "expired",
                )

                self.assertFalse(
                    gc.enqueue_one_expired_import()
                )

                db.execute(
                    """
                    UPDATE pdf_imports
                    SET updated_at =
                        now() - interval '20 minutes'
                    WHERE id = %s
                    """,
                    (item["id"],),
                )

                result = gc.run_cleanup()

                self.assertEqual(result["imports"], 1)
                self.assertEqual(result["removed"], 2)

                self.assert_metadata_removed(item)

    def test_07_atomic_rollback(self):

        with self.user_fixture() as fixture:

            item = self.create_import(fixture)

            original = gc.enqueue_file

            def failing_enqueue(kind, name, *, conn):

                original(kind, name, conn=conn)

                if kind == "pdf":
                    raise RuntimeError("Simulated failure")

            with patch.object(
                gc,
                "enqueue_file",
                side_effect=failing_enqueue,
            ):

                with self.assertRaises(RuntimeError):

                    gc.enqueue_one_expired_import()

            self.assert_preserved(item)

            self.assertEqual(self.queue_count(), 0)

    def test_08_durable_queue(self):

        with self.user_fixture() as fixture:

            item = self.create_import(fixture)

            self.assertTrue(
                gc.enqueue_one_expired_import()
            )

            self.assert_metadata_removed(item)

            self.assertEqual(self.queue_count(), 2)

            self.assertTrue(item["pdf_path"].exists())
            self.assertTrue(item["image_path"].exists())

            # A later invocation processes committed queue rows.
            self.assertEqual(
                gc.process_one_file(),
                "removed",
            )

            self.assertEqual(
                gc.process_one_file(),
                "removed",
            )

            self.assertEqual(
                gc.process_one_file(),
                "idle",
            )

            self.assertEqual(self.queue_count(), 0)

    def test_09_retry_after_filesystem_failure(self):

        with self.user_fixture() as fixture:

            item = self.create_import(fixture)

            self.assertTrue(
                gc.enqueue_one_expired_import()
            )

            with patch.object(
                gc,
                "remove_storage_file",
                side_effect=PermissionError("Test failure"),
            ):

                self.assertEqual(
                    gc.process_one_file(),
                    "deferred",
                )

            row = db.query(
                """
                SELECT attempt_count,
                       next_attempt_at > now() AS deferred
                FROM pdf_import_file_gc
                WHERE attempt_count = 1
                """,
                one=True,
            )

            self.assertEqual(row["attempt_count"], 1)
            self.assertTrue(row["deferred"])

            self.assertEqual(self.queue_count(), 2)

            db.execute(
                """
                UPDATE pdf_import_file_gc
                SET next_attempt_at =
                    now() - interval '1 second'
                """
            )

            result = gc.run_cleanup()

            self.assertEqual(result["removed"], 2)
            self.assertEqual(self.queue_count(), 0)

            self.assertFalse(item["pdf_path"].exists())
            self.assertFalse(item["image_path"].exists())

    def test_10_registered_files_preserved(self):

        with self.user_fixture() as fixture:

            item = self.create_import(
                fixture,
                status="saved",
            )

            with db.transaction() as conn:

                gc.enqueue_file(
                    "pdf",
                    item["pdf_name"],
                    conn=conn,
                )

                gc.enqueue_file(
                    "image",
                    item["image_name"],
                    conn=conn,
                )

            result = gc.run_cleanup()

            self.assertEqual(result["preserved"], 2)

            self.assert_preserved(item)

            self.assertEqual(self.queue_count(), 0)

    def test_11_missing_files_are_idempotent(self):

        with self.user_fixture() as fixture:

            item = self.create_import(fixture)

            self.assertTrue(
                gc.enqueue_one_expired_import()
            )

            item["pdf_path"].unlink()
            item["image_path"].unlink()

            result = gc.run_cleanup()

            self.assertEqual(result["missing"], 2)

            self.assertEqual(self.queue_count(), 0)

            self.assertEqual(
                gc.process_one_file(),
                "idle",
            )

    def test_12_concurrent_cleanup(self):

        with self.user_fixture() as fixture:

            item = self.create_import(fixture)

            with ThreadPoolExecutor(max_workers=2) as pool:

                futures = [
                    pool.submit(
                        gc.enqueue_one_expired_import
                    )
                    for _ in range(2)
                ]

                results = [
                    future.result(timeout=30)
                    for future in futures
                ]

            self.assertEqual(
                sorted(results),
                [False, True],
            )

            self.assertEqual(self.queue_count(), 2)

            with ThreadPoolExecutor(max_workers=2) as pool:

                futures = [
                    pool.submit(gc.process_one_file)
                    for _ in range(2)
                ]

                results = [
                    future.result(timeout=30)
                    for future in futures
                ]

            self.assertEqual(
                results,
                ["removed", "removed"],
            )

            self.assert_metadata_removed(item)

            self.assertEqual(self.queue_count(), 0)

            self.assertFalse(item["pdf_path"].exists())
            self.assertFalse(item["image_path"].exists())


if __name__ == "__main__":
    unittest.main()
