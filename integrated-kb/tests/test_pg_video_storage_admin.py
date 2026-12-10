"""Integration tests against a disposable PostgreSQL database."""

import json
import os
import tempfile
import unittest
import uuid

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from app import db
from app.handlers import video_storage_admin as api
from app.video_storage import StorageRoot, StorageError
from app.video_storage_io import lock_storage_settings
from test_pg_testing_integration import verify_prepared_scratch


LEGACY_VIDEO = "17000000-0000-4000-8000-000000000001"
LEGACY_HLS = "17000000-0000-4000-8000-000000000002"

ENABLED = (
    os.environ.get("KB_STORAGE_INTEGRATION_TEST") == "1"
    and bool(os.environ.get("DATABASE_URL"))
)


class Request:

    def __init__(self, user_id, **data):
        self.user = {
            "user_id": user_id,
            "roles": ["admin"],
            "csrf_token": "test-token",
        }

        self.data = dict({
            "csrf": "test-token",
            "kind": "video",
            "root_key": "managed_video",
            "relative_path": "archive",
            "expected_revision": 1,
            "mode": "keep",
        }, **data)

    def json(self):
        return self.data


@unittest.skipUnless(
    ENABLED,
    "Disposable storage database required",
)
class VideoStorageAdminIntegrationTests(
    unittest.TestCase
):

    @classmethod
    def setUpClass(cls):
        verify_prepared_scratch()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()

        self.addCleanup(tmp.cleanup)

        self.path = Path(tmp.name)

        for name in ("archive", "second"):
            (self.path / name).mkdir()

        (self.path / ".kb-storage-id").write_text(
            "a" * 64
        )

        self.root = StorageRoot(
            "managed_video",
            "video",
            self.path,
            True,
        )

        from app import video_storage_registry as registry

        legacy_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(legacy_tmp.cleanup)

        legacy_base = Path(legacy_tmp.name)
        legacy_video = legacy_base / "videos"
        legacy_hls = legacy_base / "hls"

        legacy_video.mkdir()
        legacy_hls.mkdir()

        roots = {
            "managed_video": self.root,
            "legacy_video": StorageRoot(
                "legacy_video", "video",
                legacy_video, True,
            ),
            "legacy_hls": StorageRoot(
                "legacy_hls", "hls",
                legacy_hls, False,
            ),
        }

        self.enterContext(patch.object(
            api,
            "configured_roots",
            return_value=roots,
        ))

        self.enterContext(patch.object(
            registry,
            "configured_roots",
            return_value=roots,
        ))

        env_patch = patch.dict(
            os.environ,
            {
                "KB_STORAGE_ID_MANAGED_VIDEO":
                    "a" * 64,
            },
        )

        env_patch.start()
        self.addCleanup(env_patch.stop)

        self.user_id = str(uuid.uuid4())
        self.video_id = str(uuid.uuid4())

        with db.transaction() as conn:

            db.execute(
                "DELETE FROM video_storage_migrations",
                conn=conn,
            )

            db.execute(
                "DELETE FROM video_uploads",
                conn=conn,
            )

            db.execute(
                """
                UPDATE video_storage_settings
                SET location_id = CASE
                    WHEN kind = 'video'
                        THEN %s::uuid
                    ELSE %s::uuid
                END,
                revision = 1
                """,
                (LEGACY_VIDEO, LEGACY_HLS),
                conn=conn,
            )

            db.execute(
                """
                DELETE FROM video_storage_locations
                WHERE root_key LIKE 'managed_%%'
                """,
                conn=conn,
            )

            db.execute(
                """
                INSERT INTO users (
                    id,
                    username,
                    email,
                    display_name
                )
                VALUES (%s, %s, %s, %s)
                """,
                (
                    self.user_id,
                    self.user_id,
                    self.user_id + "@example.invalid",
                    "Storage test",
                ),
                conn=conn,
            )

            db.execute(
                """
                INSERT INTO video_uploads (
                    id,
                    uploaded_by,
                    filename,
                    storage_name,
                    media_type,
                    byte_size
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    self.video_id,
                    self.user_id,
                    "existing.mp4",
                    uuid.uuid4().hex + ".mp4",
                    "video/mp4",
                    1024,
                ),
                conn=conn,
            )

    def request(self, **changes):
        return Request(
            self.user_id,
            **changes,
        )

    def current(self):
        return db.query(
            """
            SELECT
                s.location_id,
                s.revision,
                l.root_key,
                l.relative_path
            FROM video_storage_settings s
            JOIN video_storage_locations l
              ON l.id = s.location_id
            WHERE s.kind = 'video'
            """,
            one=True,
        )

    def switch(self, **changes):
        return api.update_settings(
            self.request(**changes)
        )

    def test_successful_switch(self):
        response = self.switch()

        self.assertEqual(response.status, "200 OK")

        body = json.loads(response.body)

        self.assertTrue(body["changed"])
        self.assertEqual(body["revision"], 2)

        current = self.current()

        self.assertEqual(
            current["root_key"],
            "managed_video",
        )

        self.assertEqual(
            current["relative_path"],
            "archive",
        )

    def test_existing_video_preserved(self):
        self.switch()

        row = db.query(
            """
            SELECT
                video_storage_id,
                hls_storage_id,
                byte_size,
                filename
            FROM video_uploads
            WHERE id = %s
            """,
            (self.video_id,),
            one=True,
        )

        self.assertEqual(
            str(row["video_storage_id"]),
            LEGACY_VIDEO,
        )

        self.assertEqual(
            str(row["hls_storage_id"]),
            LEGACY_HLS,
        )

        self.assertEqual(row["byte_size"], 1024)
        self.assertEqual(row["filename"], "existing.mp4")

    def test_audit_record(self):
        self.switch()

        row = db.query(
            """
            SELECT action, event_data
            FROM audit_log
            WHERE actor_id = %s
              AND action =
                'video_storage.settings.update'
            """,
            (self.user_id,),
            one=True,
        )

        self.assertIsNotNone(row)

        self.assertEqual(
            row["event_data"]["mode"],
            "keep",
        )

        self.assertEqual(
            row["event_data"]["revision"],
            2,
        )

    def test_stale_revision(self):
        self.switch()

        response = self.switch(
            relative_path="second"
        )

        self.assertEqual(
            response.status,
            "409 Conflict",
        )

        self.assertEqual(
            self.current()["relative_path"],
            "archive",
        )

    def test_noop_preserves_revision(self):
        self.switch()

        response = self.switch(
            expected_revision=2
        )

        body = json.loads(response.body)

        self.assertFalse(body["changed"])
        self.assertEqual(body["revision"], 2)

    def test_second_switch(self):
        self.switch()

        response = self.switch(
            expected_revision=2,
            relative_path="second",
        )

        self.assertEqual(
            response.status,
            "200 OK",
        )

        self.assertEqual(
            self.current()["revision"],
            3,
        )

    def test_reuse_existing_location(self):
        self.switch()

        first = self.current()["location_id"]

        self.switch(
            expected_revision=2,
            relative_path="second",
        )

        self.switch(
            expected_revision=3,
        )

        self.assertEqual(
            self.current()["location_id"],
            first,
        )

    def test_missing_directory_rejected(self):
        with self.assertRaises(StorageError):
            self.switch(
                relative_path="missing"
            )

        self.assertEqual(
            self.current()["revision"],
            1,
        )

    def test_missing_marker_rejected(self):
        (self.path / ".kb-storage-id").unlink()

        with self.assertRaises(StorageError):
            self.switch()

        self.assertEqual(
            self.current()["revision"],
            1,
        )

    def test_overlapping_location_rejected(self):
        self.switch()

        (self.path / "archive" / "nested").mkdir()

        with self.assertRaises(StorageError):
            self.switch(
                expected_revision=2,
                relative_path="archive/nested",
            )

        self.assertEqual(
            self.current()["revision"],
            2,
        )

    def test_parent_location_rejected(self):
        self.switch()

        with self.assertRaises(StorageError):
            self.switch(
                expected_revision=2,
                relative_path="",
            )

        self.assertEqual(
            self.current()["revision"],
            2,
        )

    def test_audit_failure_rolls_back(self):
        with patch.object(
            api.audit,
            "log",
            side_effect=RuntimeError("test failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.switch()

        self.assertEqual(
            self.current()["revision"],
            1,
        )

        row = db.query(
            """
            SELECT count(*) AS count
            FROM video_storage_locations
            WHERE root_key = 'managed_video'
            """,
            one=True,
        )

        self.assertEqual(row["count"], 0)

    def test_active_migration_blocks_switch(self):
        self.switch()

        target = self.current()["location_id"]

        with db.transaction() as conn:
            db.execute(
                """
                INSERT INTO video_storage_migrations (
                    kind,
                    source_location_id,
                    target_location_id,
                    requested_by
                )
                VALUES ('video', %s, %s, %s)
                """,
                (
                    LEGACY_VIDEO,
                    target,
                    self.user_id,
                ),
                conn=conn,
            )

        response = self.switch(
            expected_revision=2,
            relative_path="second",
        )

        self.assertEqual(
            response.status,
            "409 Conflict",
        )

    def test_concurrent_switch(self):
        barrier = Barrier(2)

        def change(path):
            barrier.wait(timeout=10)

            return self.switch(
                relative_path=path
            ).status

        with ThreadPoolExecutor(
            max_workers=2
        ) as executor:

            first = executor.submit(
                change, "archive"
            )

            second = executor.submit(
                change, "second"
            )

            statuses = sorted([
                first.result(timeout=30),
                second.result(timeout=30),
            ])

        self.assertEqual(
            statuses,
            ["200 OK", "409 Conflict"],
        )

        self.assertEqual(
            self.current()["revision"],
            2,
        )

    def test_shared_lock_blocks_exclusive_lock(self):
        with db.transaction() as first:
            lock_storage_settings(first)

            with db.transaction() as second:
                row = db.query(
                    """
                    SELECT pg_try_advisory_xact_lock(
                        17017, 1
                    ) AS acquired
                    """,
                    one=True,
                    conn=second,
                )

                self.assertFalse(row["acquired"])

        with db.transaction() as conn:
            row = db.query(
                """
                SELECT pg_try_advisory_xact_lock(
                    17017, 1
                ) AS acquired
                """,
                one=True,
                conn=conn,
            )

            self.assertTrue(row["acquired"])


if __name__ == "__main__":
    unittest.main()
