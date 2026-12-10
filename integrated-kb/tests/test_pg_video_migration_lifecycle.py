"""Real migration lifecycle tests on disposable PostgreSQL."""

import os
import tempfile
import unittest

from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from app import db
from app import video_storage_migration as m
from app import video_storage_worker as worker
from app.video_storage import StorageRoot, StorageError
from app.video_storage_registry import StorageLocation
from test_pg_testing_integration import verify_prepared_scratch


LEGACY_VIDEO = "17000000-0000-4000-8000-000000000001"


@unittest.skipUnless(
    os.environ.get("KB_STORAGE_INTEGRATION_TEST") == "1" and os.environ.get("DATABASE_URL"),
    "Disposable PostgreSQL required",
)
class VideoMigrationLifecycleTests(unittest.TestCase):

    def setUp(self):
        # Also called by the cleanup suite, before creating files or changing rows.
        verify_prepared_scratch()

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)
        self.source = self.root / "source"
        self.target = self.root / "target"

        self.source.mkdir()
        self.target.mkdir()

        marker = "a" * 64
        (self.root / ".kb-storage-id").write_text(marker)

        self.source_id = str(uuid4())
        self.target_id = str(uuid4())
        self.user_id = str(uuid4())
        self.video_id = str(uuid4())

        self.name = uuid4().hex + ".mp4"
        self.content = b"migration-integration-video"

        (self.source / self.name).write_bytes(self.content)

        root = StorageRoot(
            "managed_video", "video", self.root, True,
        )

        self.locations = {
            self.source_id: StorageLocation(
                self.source_id, "video", root, "source",
            ),
            self.target_id: StorageLocation(
                self.target_id, "video", root, "target",
            ),
        }

        self.enterContext(patch.dict(
            os.environ,
            {"KB_STORAGE_ID_MANAGED_VIDEO": marker},
        ))

        self.enterContext(patch.object(
            m, "get_location",
            side_effect=self.get_location,
        ))

        worker.STOP.clear()
        self.addCleanup(worker.STOP.clear)

        with db.transaction() as conn:
            for table in (
                "video_storage_migration_files",
                "video_storage_migrations",
                "video_uploads",
            ):
                db.execute(
                    f"DELETE FROM {table}",
                    conn=conn,
                )

            db.execute("""
                UPDATE video_storage_settings
                SET location_id = %s
                WHERE kind = 'video'
            """, (LEGACY_VIDEO,), conn=conn)

            db.execute("""
                DELETE FROM video_storage_locations
                WHERE root_key = 'managed_video'
            """, conn=conn)

            db.execute("""
                INSERT INTO users
                    (id,email,username,display_name)
                VALUES (%s,%s,%s,%s)
            """, (
                self.user_id,
                self.user_id + "@test.invalid",
                self.user_id,
                "Migration test",
            ), conn=conn)

            for location_id, path in (
                (self.source_id, "source"),
                (self.target_id, "target"),
            ):
                db.execute("""
                    INSERT INTO video_storage_locations
                        (id,kind,root_key,relative_path)
                    VALUES (%s,'video','managed_video',%s)
                """, (location_id, path), conn=conn)

            db.execute("""
                UPDATE video_storage_settings
                SET location_id = %s, revision = 1
                WHERE kind = 'video'
            """, (self.source_id,), conn=conn)

            self.insert_video(
                conn, self.video_id,
                self.name, self.content,
            )

    def get_location(self, location_id, kind, conn=None):
        self.assertEqual(kind, "video")
        return self.locations[str(location_id)]

    def insert_video(self, conn, video_id, name, content):
        db.execute("""
            INSERT INTO video_uploads
                (id,uploaded_by,filename,storage_name,
                 media_type,byte_size,video_storage_id)
            VALUES (%s,%s,%s,%s,'video/mp4',%s,%s)
        """, (
            video_id, self.user_id, name, name,
            len(content), self.source_id,
        ), conn=conn)

    def create_job(self):
        with db.transaction() as conn:
            job = m.create_job(
                conn, "video", self.source_id,
                self.target_id, self.user_id,
            )
        return job["id"]

    def current_location(self):
        row = db.query("""
            SELECT location_id
            FROM video_storage_settings
            WHERE kind = 'video'
        """, one=True)

        return str(row["location_id"])

    def video_location(self, video_id=None):
        row = db.query("""
            SELECT video_storage_id
            FROM video_uploads WHERE id = %s
        """, (video_id or self.video_id,), one=True)

        return str(row["video_storage_id"])

    def journal(self, job_id):
        return db.query("""
            SELECT * FROM video_storage_migration_files
            WHERE migration_id = %s
            ORDER BY relative_path
        """, (job_id,))

    def assert_source_active(self):
        self.assertEqual(
            self.current_location(), self.source_id,
        )
        self.assertEqual(
            self.video_location(), self.source_id,
        )

    def prepare_copy(self):
        job_id = self.create_job()
        m.prepare_job(job_id)
        self.assertTrue(m.copy_next(job_id))
        return job_id

    def test_create_job(self):
        job = m.get_job(self.create_job())
        self.assertEqual(job["status"], "pending")
        self.assert_source_active()

    def test_duplicate_active_job(self):
        self.create_job()
        with self.assertRaises(StorageError):
            self.create_job()

    def test_prepare_inventory(self):
        job_id = self.create_job()
        job = m.prepare_job(job_id)

        self.assertEqual(job["status"], "copying")
        self.assertEqual(job["total_files"], 1)
        self.assertEqual(job["total_bytes"], len(self.content))
        self.assertEqual(len(self.journal(job_id)), 1)

    def test_copy_progress(self):
        job_id = self.prepare_copy()
        job = m.get_job(job_id)

        self.assertEqual(job["copied_files"], 1)
        self.assertEqual(job["copied_bytes"], len(self.content))
        self.assertEqual(
            self.journal(job_id)[0]["status"], "verified",
        )
        self.assert_source_active()

    def test_complete_migration(self):
        job_id = self.create_job()

        self.assertEqual(worker.run_once(), "completed")
        self.assertEqual(
            m.get_job(job_id)["status"], "completed",
        )
        self.assertEqual(
            self.current_location(), self.target_id,
        )
        self.assertEqual(
            self.video_location(), self.target_id,
        )
        self.assertEqual(
            (self.target / self.name).read_bytes(),
            self.content,
        )
        self.assertEqual(
            (self.source / self.name).read_bytes(),
            self.content,
        )

    def test_resume_after_copy(self):
        job_id = self.prepare_copy()

        self.assertEqual(worker.run_once(), "completed")
        self.assertEqual(len(self.journal(job_id)), 1)
        self.assertEqual(
            self.journal(job_id)[0]["attempts"], 1,
        )

    def test_incomplete_switch_denied(self):
        job_id = self.create_job()
        m.prepare_job(job_id)

        self.assertFalse(m.finalize_job(job_id))
        self.assert_source_active()

    def test_corrupted_target_blocks_switch(self):
        job_id = self.prepare_copy()
        (self.target / self.name).write_bytes(b"corrupted")

        with self.assertRaises(StorageError):
            m.finalize_job(job_id)

        self.assert_source_active()

    def test_missing_source_blocks_switch(self):
        job_id = self.prepare_copy()
        (self.source / self.name).unlink()

        with self.assertRaises((StorageError, OSError)):
            m.finalize_job(job_id)

        self.assert_source_active()

    def test_new_upload_before_switch(self):
        job_id = self.prepare_copy()

        video_id = str(uuid4())
        name = uuid4().hex + ".mp4"
        content = b"new-video-during-migration"

        (self.source / name).write_bytes(content)

        with db.transaction() as conn:
            m.lock_storage_settings(conn)
            self.insert_video(conn, video_id, name, content)

        self.assertFalse(m.finalize_job(job_id))
        self.assertEqual(len(self.journal(job_id)), 2)

        self.assertTrue(m.copy_next(job_id))
        self.assertTrue(m.finalize_job(job_id))

        self.assertEqual(
            self.video_location(video_id), self.target_id,
        )
        self.assertEqual(
            (self.target / name).read_bytes(), content,
        )

    def test_audit_failure_rolls_back_switch(self):
        job_id = self.prepare_copy()

        with patch.object(
            m.audit, "log",
            side_effect=RuntimeError("audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                m.finalize_job(job_id)

        self.assert_source_active()
        self.assertEqual(
            m.get_job(job_id)["status"], "copying",
        )

        self.assertTrue(m.finalize_job(job_id))

    def test_worker_failure_persisted(self):
        job_id = self.create_job()
        (self.source / self.name).unlink()

        self.assertEqual(worker.run_once(), "failed")

        job = m.get_job(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertTrue(job["error_code"])
        self.assert_source_active()

    def test_target_conflict_preserved(self):
        job_id = self.create_job()
        conflict = b"existing-unrelated-file"

        (self.target / self.name).write_bytes(conflict)

        self.assertEqual(worker.run_once(), "failed")
        self.assertEqual(
            m.get_job(job_id)["status"], "failed",
        )
        self.assertEqual(
            (self.target / self.name).read_bytes(), conflict,
        )
        self.assertEqual(
            (self.source / self.name).read_bytes(),
            self.content,
        )
        self.assert_source_active()

    def test_session_lock_survives_commit(self):
        first = db.get_conn()
        second = db.get_conn()

        try:
            self.assertTrue(
                worker.acquire_session_lock(first)
            )

            first.commit()

            self.assertFalse(
                worker.acquire_session_lock(second)
            )

            first.close()

            self.assertTrue(
                worker.acquire_session_lock(second)
            )
        finally:
            first.close()
            second.close()

    def test_closed_worker_connection(self):
        job_id = self.create_job()
        conn = db.get_conn()

        try:
            self.assertTrue(
                worker.acquire_session_lock(conn)
            )
        finally:
            conn.close()

        with self.assertRaises(StorageError):
            m.prepare_job(job_id, conn=conn)

        self.assertEqual(
            m.get_job(job_id)["status"], "pending",
        )
        self.assert_source_active()

    def test_second_worker_blocked(self):
        job_id = self.create_job()
        conn = db.get_conn()

        try:
            self.assertTrue(
                worker.acquire_session_lock(conn)
            )

            self.assertEqual(worker.run_once(), "busy")

            self.assertEqual(
                m.get_job(job_id)["status"], "pending",
            )
        finally:
            conn.close()

        self.assertEqual(worker.run_once(), "completed")

    def test_completed_job_not_failed(self):
        job_id = self.create_job()

        self.assertEqual(worker.run_once(), "completed")

        self.assertFalse(
            worker.mark_failed(job_id, "filesystem_error")
        )

        self.assertEqual(
            m.get_job(job_id)["status"], "completed",
        )


if __name__ == "__main__":
    unittest.main()
