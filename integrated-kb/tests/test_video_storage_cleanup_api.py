import unittest

from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.video_storage import StorageError
from app.handlers import video_storage_migrations as api
from app import video_storage_cleanup_service as service


class CleanupApiTests(unittest.TestCase):

    def setUp(self):
        self.job_id = str(uuid4())
        self.user_id = str(uuid4())

        self.req = SimpleNamespace(
            user={
                "user_id": self.user_id,
                "roles": ["admin"],
            }
        )

        self.data = {
            "csrf": "test-csrf",
            "confirmation": "DELETE_OLD_COPIES",
        }

        csrf = patch.object(
            api.access,
            "csrf",
            return_value=self.data,
        )

        cleanup = patch.object(
            service,
            "cleanup_batch",
            return_value={
                "processed": 5,
                "batch_size": 5,
            },
        )

        response = patch.object(
            api,
            "response",
            side_effect=lambda data, status="200 OK": (
                data, status
            ),
        )

        self.csrf = csrf.start()
        self.cleanup = cleanup.start()
        self.response = response.start()

        self.addCleanup(csrf.stop)
        self.addCleanup(cleanup.stop)
        self.addCleanup(response.stop)

    def call(self):
        return api.cleanup_job(
            self.req,
            self.job_id,
        )

    def assert_denied(self):
        self.call()
        self.cleanup.assert_not_called()

    def test_anonymous_denied(self):
        self.req.user = None
        self.assert_denied()

    def test_non_admin_denied(self):
        self.req.user["roles"] = ["user"]
        self.assert_denied()

    def test_invalid_uuid_denied(self):
        self.job_id = "../invalid"
        self.assert_denied()

    def test_missing_csrf_denied(self):
        self.csrf.return_value = None
        self.assert_denied()

    def test_missing_confirmation_denied(self):
        self.data.pop("confirmation")
        self.assert_denied()

    def test_wrong_confirmation_denied(self):
        self.data["confirmation"] = "DELETE"
        self.assert_denied()

    def test_unknown_fields_denied(self):
        self.data["path"] = "/etc"
        self.assert_denied()

    def test_successful_cleanup(self):
        data, status = self.call()

        self.assertEqual(status, "200 OK")
        self.assertTrue(data["ok"])
        self.assertEqual(data["processed"], 5)

        self.cleanup.assert_called_once_with(
            self.job_id,
            self.user_id,
        )

    def test_storage_error(self):
        self.cleanup.side_effect = StorageError(
            "cleanup_grace_period"
        )

        data, status = self.call()

        self.assertEqual(status, "409 Conflict")
        self.assertEqual(
            data["error"],
            "cleanup_grace_period",
        )

    def test_filesystem_error(self):
        self.cleanup.side_effect = OSError(
            "simulated disk failure"
        )

        data, status = self.call()

        self.assertEqual(status, "409 Conflict")
        self.assertEqual(
            data["error"],
            "filesystem_error",
        )


if __name__ == "__main__":
    unittest.main()
