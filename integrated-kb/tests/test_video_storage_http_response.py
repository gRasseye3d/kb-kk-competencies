import json
import unittest

from app.handlers import video_storage_migrations as api


class StorageHttpResponseTests(unittest.TestCase):

    def check_response(self, response, status):
        self.assertEqual(response.status, status)

        for header in response.headers:
            self.assertIsInstance(header, tuple)
            self.assertEqual(len(header), 2)

            self.assertIsInstance(header[0], str)
            self.assertIsInstance(header[1], str)

        headers = dict(response.headers)

        self.assertEqual(
            headers["Cache-Control"],
            "no-store",
        )

        self.assertIn(
            "application/json",
            headers["Content-Type"],
        )

        return json.loads(response.body)

    def test_success_response(self):
        response = api.response({"ok": True})

        data = self.check_response(
            response,
            "200 OK",
        )

        self.assertTrue(data["ok"])

    def test_created_response(self):
        response = api.response(
            {"job": {"status": "pending"}},
            "201 Created",
        )

        data = self.check_response(
            response,
            "201 Created",
        )

        self.assertEqual(
            data["job"]["status"],
            "pending",
        )

    def test_conflict_response(self):
        response = api.conflict(
            "cleanup_grace_period"
        )

        data = self.check_response(
            response,
            "409 Conflict",
        )

        self.assertEqual(
            data["error"],
            "cleanup_grace_period",
        )


if __name__ == "__main__":
    unittest.main()
