import unittest

from types import SimpleNamespace
from unittest.mock import patch

from app.handlers import video_storage_migrations as api


class VideoStorageMigrationApiTests(unittest.TestCase):

    def request(self, roles=None):
        return SimpleNamespace(
            user=None if roles is None else {
                "user_id": "test-user",
                "roles": roles,
            }
        )

    def test_anonymous_list(self):
        with patch.object(api, "denied") as denied:
            api.list_jobs(self.request())
            denied.assert_called_once()

    def test_nonadmin_list(self):
        with patch.object(api, "denied") as denied:
            api.list_jobs(self.request(["reader"]))
            denied.assert_called_once()

    def test_anonymous_create(self):
        with patch.object(api, "denied") as denied:
            api.create_job(self.request())
            denied.assert_called_once()

    def test_nonadmin_create(self):
        with patch.object(api, "denied") as denied:
            api.create_job(self.request(["reader"]))
            denied.assert_called_once()

    def test_nonadmin_cancel(self):
        with patch.object(api, "denied") as denied:
            api.cancel_job(self.request(["reader"]), "job")
            denied.assert_called_once()

    def test_nonadmin_retry(self):
        with patch.object(api, "denied") as denied:
            api.retry_job(self.request(["reader"]), "job")
            denied.assert_called_once()

    def test_invalid_uuid(self):
        self.assertIsNone(api.valid_uuid("../etc/passwd"))

    def test_valid_uuid(self):
        value = "17000000-0000-4000-8000-000000000001"
        self.assertEqual(api.valid_uuid(value), value)

    def test_invalid_job_request(self):
        with patch.object(api, "invalid") as invalid:
            api.get_job(self.request(["admin"]), "invalid")
            invalid.assert_called_once()

    def test_list_jobs(self):
        with patch.object(api.db, "query", return_value=[]) as query:
            with patch.object(api, "response") as response:
                api.list_jobs(self.request(["admin"]))
                query.assert_called_once()
                response.assert_called_once_with({"jobs": []})

    def test_invalid_payload(self):
        with patch.object(api.access, "csrf", return_value={}):
            with patch.object(api, "invalid") as invalid:
                api.create_job(self.request(["admin"]))
                invalid.assert_called_once()

    def test_unknown_field(self):
        with patch.object(
            api.access, "csrf",
            return_value={"unexpected": True},
        ):
            with patch.object(api, "invalid") as invalid:
                api.create_job(self.request(["admin"]))
                invalid.assert_called_once()

    def test_csrf_failure_stops_creation(self):
        with patch.object(
            api.access, "csrf",
            side_effect=PermissionError("csrf"),
        ):
            with patch.object(api.db, "transaction") as transaction:
                with self.assertRaises(PermissionError):
                    api.create_job(self.request(["admin"]))
                transaction.assert_not_called()

    def test_cancel_invalid_uuid(self):
        with patch.object(api.access, "csrf", return_value={}):
            with patch.object(api, "invalid") as invalid:
                api.cancel_job(
                    self.request(["admin"]), "invalid",
                )
                invalid.assert_called_once()

    def test_retry_unknown_field(self):
        with patch.object(
            api.access, "csrf",
            return_value={"unexpected": True},
        ):
            with patch.object(api, "invalid") as invalid:
                api.retry_job(
                    self.request(["admin"]), "invalid",
                )
                invalid.assert_called_once()

    def test_route_registration(self):
        from unittest.mock import MagicMock

        router = MagicMock()
        api.register(router)
        self.assertEqual(router.route.call_count, 6)
        router.route.assert_any_call(
            "POST",
            "/api/admin/video-storage/migrations/<job_id>/cleanup",
        )


if __name__ == "__main__":
    unittest.main()
