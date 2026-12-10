"""Real PostgreSQL tests for obsolete video cleanup."""

import os
import unittest

from unittest.mock import patch

from app import db
from app import video_storage_migration as m
from app import video_storage_cleanup_service as cleanup

from app.video_storage import StorageError

import test_pg_video_migration_lifecycle as fixture


@unittest.skipUnless(
    os.environ.get("KB_STORAGE_INTEGRATION_TEST") == "1" and os.environ.get("DATABASE_URL"),
    "Requires isolated PostgreSQL",
)
class CleanupIntegrationTests(unittest.TestCase):

    # Reuse the existing isolated PostgreSQL fixture
    # without inheriting its test methods.
    setUp = fixture.VideoMigrationLifecycleTests.setUp
    get_location = fixture.VideoMigrationLifecycleTests.get_location
    insert_video = fixture.VideoMigrationLifecycleTests.insert_video
    create_job = fixture.VideoMigrationLifecycleTests.create_job
    current_location = fixture.VideoMigrationLifecycleTests.current_location
    video_location = fixture.VideoMigrationLifecycleTests.video_location
    journal = fixture.VideoMigrationLifecycleTests.journal
    prepare_copy = fixture.VideoMigrationLifecycleTests.prepare_copy

    def completed(self, aged=True):
        job_id = self.prepare_copy()

        self.assertTrue(m.finalize_job(job_id))

        self.assertEqual(
            self.current_location(),
            self.target_id,
        )

        self.enterContext(patch.object(
            cleanup,
            "get_location",
            side_effect=self.get_location,
        ))

        if aged:
            with db.transaction() as conn:
                db.execute("""
                    UPDATE video_storage_migrations
                    SET finished_at =
                        now() - interval '25 hours'
                    WHERE id = %s
                """, (job_id,), conn=conn)

        return job_id

    def remove(self, job_id):
        return cleanup.cleanup_next(
            job_id, self.user_id,
        )

    def assert_retained(self, job_id):
        self.assertTrue(
            (self.source / self.name).exists()
        )

        self.assertEqual(
            self.journal(job_id)[0]["cleanup_status"],
            "retained",
        )

    def test_successful_cleanup(self):
        job_id = self.completed()

        self.assertTrue(self.remove(job_id))

        self.assertFalse(
            (self.source / self.name).exists()
        )

        self.assertEqual(
            (self.target / self.name).read_bytes(),
            self.content,
        )

        item = self.journal(job_id)[0]

        self.assertEqual(
            item["cleanup_status"], "deleted",
        )

        self.assertIsNotNone(item["deleted_at"])

        self.assertEqual(
            self.video_location(),
            self.target_id,
        )

    def test_repeat_cleanup(self):
        job_id = self.completed()

        self.assertTrue(self.remove(job_id))
        self.assertFalse(self.remove(job_id))

    def test_grace_period(self):
        job_id = self.completed(aged=False)

        with self.assertRaisesRegex(
            StorageError,
            "cleanup_grace_period",
        ):
            self.remove(job_id)

        self.assert_retained(job_id)

    def test_corrupted_target(self):
        job_id = self.completed()

        (self.target / self.name).write_bytes(
            b"corrupted-target"
        )

        with self.assertRaises(StorageError):
            self.remove(job_id)

        self.assert_retained(job_id)

    def test_missing_target(self):
        job_id = self.completed()

        (self.target / self.name).unlink()

        with self.assertRaises(FileNotFoundError):
            self.remove(job_id)

        self.assert_retained(job_id)

    def test_source_active(self):
        job_id = self.completed()

        with db.transaction() as conn:
            db.execute("""
                UPDATE video_storage_settings
                SET location_id = %s
                WHERE kind = 'video'
            """, (self.source_id,), conn=conn)

        with self.assertRaisesRegex(
            StorageError,
            "cleanup_source_active",
        ):
            self.remove(job_id)

        self.assert_retained(job_id)

    def test_source_referenced(self):
        job_id = self.completed()

        with db.transaction() as conn:
            db.execute("""
                UPDATE video_uploads
                SET video_storage_id = %s
                WHERE id = %s
            """, (
                self.source_id, self.video_id,
            ), conn=conn)

        with self.assertRaisesRegex(
            StorageError,
            "cleanup_source_referenced",
        ):
            self.remove(job_id)

        self.assert_retained(job_id)

    def test_audit_failure_preserves_source(self):
        job_id = self.completed()

        with patch.object(
            cleanup.audit,
            "log",
            side_effect=RuntimeError("audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.remove(job_id)

        self.assert_retained(job_id)

    def test_recovery_after_journal_failure(self):
        job_id = self.completed()

        original_execute = db.execute

        def fail_update(sql, *args, **kwargs):
            if "SET cleanup_status = 'deleted'" in sql:
                raise RuntimeError(
                    "simulated journal failure"
                )

            return original_execute(
                sql, *args, **kwargs,
            )

        with patch.object(
            db, "execute",
            side_effect=fail_update,
        ):
            with self.assertRaises(RuntimeError):
                self.remove(job_id)

        # The filesystem operation cannot be rolled back.
        self.assertFalse(
            (self.source / self.name).exists()
        )

        self.assertEqual(
            self.journal(job_id)[0]["cleanup_status"],
            "retained",
        )

        self.assertEqual(
            (self.target / self.name).read_bytes(),
            self.content,
        )

        intent = db.query("""
            SELECT count(*) AS total
            FROM audit_log
            WHERE action = 'video_storage.cleanup.intent'
              AND object_id = %s
              AND actor_id = %s
        """, (job_id, self.user_id), one=True)

        self.assertEqual(intent["total"], 1)

        # Reconcile the journal on an explicit retry.
        self.assertTrue(self.remove(job_id))

        self.assertEqual(
            self.journal(job_id)[0]["cleanup_status"],
            "deleted",
        )

    def test_intent_committed_before_unlink(self):
        job_id = self.completed()
        original = cleanup.cleanup_item

        def verify_intent(*args, **kwargs):
            row = db.query("""
                SELECT count(*) AS total
                FROM audit_log
                WHERE action = 'video_storage.cleanup.intent'
                  AND object_id = %s
                  AND actor_id = %s
            """, (job_id, self.user_id), one=True)

            self.assertEqual(row["total"], 1)
            return original(*args, **kwargs)

        with patch.object(
            cleanup,
            "cleanup_item",
            side_effect=verify_intent,
        ):
            self.assertTrue(self.remove(job_id))

    def test_cleanup_rechecks_after_intent(self):
        job_id = self.completed()
        original = cleanup.select_cleanup_item
        calls = 0

        def change_setting(conn, selected_job):
            nonlocal calls
            calls += 1

            if calls == 2:
                db.execute("""
                    UPDATE video_storage_settings
                    SET location_id = %s
                    WHERE kind = 'video'
                """, (self.source_id,), conn=conn)

            return original(conn, selected_job)

        with patch.object(
            cleanup,
            "select_cleanup_item",
            side_effect=change_setting,
        ):
            with self.assertRaisesRegex(
                StorageError,
                "cleanup_source_active",
            ):
                self.remove(job_id)

        self.assert_retained(job_id)

    def test_cleanup_audit_record(self):
        job_id = self.completed()

        self.assertTrue(self.remove(job_id))

        row = db.query("""
            SELECT count(*) AS total
            FROM audit_log
            WHERE action = 'video_storage.cleanup.file'
              AND object_id = %s
              AND actor_id = %s
        """, (
            job_id, self.user_id,
        ), one=True)

        self.assertEqual(row["total"], 1)


if __name__ == "__main__":
    unittest.main()
