import unittest

from unittest.mock import patch

from app.video_storage import StorageError
from app import video_storage_cleanup_service as service


class CleanupServiceTests(unittest.TestCase):

    def setUp(self):
        self.conn = object()

        self.job = {
            "id": "migration",
            "status": "completed",
            "source_location_id": "source",
            "target_location_id": "target",
        }

    def check(self, results):
        with patch.object(
            service.db,
            "query",
            side_effect=results,
        ):
            service.ensure_cleanup_allowed(
                self.conn,
                self.job,
            )

    def test_completed_migration_allowed(self):
        self.check([
            {"seconds": 86400},
            None, None, None, None,
        ])

    def test_pending_migration_denied(self):
        self.job["status"] = "pending"

        with self.assertRaisesRegex(
            StorageError,
            "cleanup_migration_not_completed",
        ):
            self.check([])

    def test_failed_migration_denied(self):
        self.job["status"] = "failed"

        with self.assertRaises(StorageError):
            self.check([])

    def test_grace_period(self):
        with self.assertRaisesRegex(
            StorageError,
            "cleanup_grace_period",
        ):
            self.check([{"seconds": 86399}])

    def test_missing_finished_at(self):
        with self.assertRaises(StorageError):
            self.check([{"seconds": None}])

    def test_active_migration(self):
        with self.assertRaisesRegex(
            StorageError,
            "storage_migration_active",
        ):
            self.check([
                {"seconds": 86400},
                {"id": "active"},
            ])

    def test_source_active(self):
        with self.assertRaisesRegex(
            StorageError,
            "cleanup_source_active",
        ):
            self.check([
                {"seconds": 86400},
                None,
                {"kind": "video"},
            ])

    def test_source_referenced(self):
        with self.assertRaisesRegex(
            StorageError,
            "cleanup_source_referenced",
        ):
            self.check([
                {"seconds": 86400},
                None,
                None,
                {"id": "video"},
            ])

    def test_location_reused(self):
        with self.assertRaisesRegex(
            StorageError,
            "cleanup_location_reused",
        ):
            self.check([
                {"seconds": 86400},
                None,
                None,
                None,
                {"id": "later"},
            ])

    def test_unverified_item(self):
        with self.assertRaisesRegex(
            StorageError,
            "cleanup_item_not_verified",
        ):
            service.cleanup_item(
                "video", 1, 2,
                {"status": "pending"},
            )

    def test_batch_limit(self):
        self.assertEqual(service.CLEANUP_BATCH_SIZE, 1)

        with patch.object(
            service, "cleanup_next",
            return_value=True,
        ) as cleanup:
            result = service.cleanup_batch(
                "job", "admin",
            )

            self.assertEqual(result["processed"], 1)
            self.assertEqual(result["batch_size"], 1)

            cleanup.assert_called_once_with(
                "job", "admin",
            )

    def test_batch_stops_when_complete(self):
        with patch.object(
            service, "CLEANUP_BATCH_SIZE", 5,
        ), patch.object(
            service, "cleanup_next",
            side_effect=[True, True, False],
        ) as cleanup:
            result = service.cleanup_batch(
                "job", "admin",
            )

            self.assertEqual(result["processed"], 2)
            self.assertEqual(cleanup.call_count, 3)

    def test_sequential_cleanup_requests(self):
        with patch.object(
            service, "cleanup_next",
            side_effect=[True, True, False],
        ) as cleanup:
            results = [
                service.cleanup_batch("job", "admin")
                for _ in range(3)
            ]

            self.assertEqual(
                [item["processed"] for item in results],
                [1, 1, 0],
            )

            self.assertEqual(cleanup.call_count, 3)

    def test_empty_batch(self):
        with patch.object(
            service, "cleanup_next",
            return_value=False,
        ):
            result = service.cleanup_batch(
                "job", "admin",
            )

            self.assertEqual(
                result["processed"], 0,
            )


if __name__ == "__main__":
    unittest.main()
