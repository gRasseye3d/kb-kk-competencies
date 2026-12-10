"""Password management contracts using disposable PostgreSQL."""

import hashlib
import json
import os
import secrets
import unittest
import uuid

from unittest.mock import patch

from app import auth, db
from app.handlers import passwords
from test_pg_testing_integration import verify_prepared_scratch

SAFE_DATABASE = (
    os.environ.get("KB_PASSWORD_TEST_DB") == "1"
    and bool(os.environ.get("DATABASE_URL"))
)

OLD = "Old sample passphrase 47"
NEW = "River forest lantern 82"
OTHER = "Mountain winter lantern 93"


class Request:

    def __init__(self, uid, token, csrf, payload=None):
        self.user = {
            "user_id": uid,
            "csrf_token": csrf,
            "roles": [],
        }

        self.cookies = {
            auth.cookie_name(): token,
        }

        self.payload = payload or {}

    def json(self):
        return self.payload


@unittest.skipUnless(
    SAFE_DATABASE,
    "Dedicated disposable password database required",
)
class PostgreSQLPasswordTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        verify_prepared_scratch()
        cls.old_hash = auth.hash_password(OLD)

    def setUp(self):
        self.uid = self.create_user()
        self.foreign_uid = self.create_user()

        self.token, self.csrf = self.create_session(
            self.uid
        )

        self.other_token, self.other_csrf = (
            self.create_session(self.uid)
        )

        self.foreign_token, self.foreign_csrf = (
            self.create_session(self.foreign_uid)
        )

    def create_user(self):
        uid = str(uuid.uuid4())
        username = "password_test_" + uuid.uuid4().hex

        db.execute(
            """INSERT INTO users
                   (id, email, username,
                    display_name, password_hash)
               VALUES (%s,%s,%s,%s,%s)""",
            (
                uid,
                username + "@example.invalid",
                username,
                "Password test",
                self.old_hash,
            ),
        )

        self.addCleanup(
            self.remove_user,
            uid,
        )

        return uid

    def remove_user(self, uid):
        with db.transaction() as conn:
            db.execute(
                "DELETE FROM audit_log WHERE actor_id=%s",
                (uid,),
                conn=conn,
            )

            db.execute(
                "DELETE FROM sessions WHERE user_id=%s",
                (uid,),
                conn=conn,
            )

            db.execute(
                "DELETE FROM users WHERE id=%s",
                (uid,),
                conn=conn,
            )

    @staticmethod
    def token_hash(token):
        return hashlib.sha256(
            token.encode()
        ).hexdigest()

    def create_session(self, uid):
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)

        db.execute(
            """INSERT INTO sessions
                   (token,user_id,csrf_token,expires_at)
               VALUES (%s,%s,%s,
                   now() + interval '12 hours')""",
            (
                self.token_hash(token),
                uid,
                csrf,
            ),
        )

        return token, csrf

    def request(
        self,
        current=OLD,
        new=NEW,
        confirmation=None,
        token=None,
        csrf=None,
    ):
        csrf = self.csrf if csrf is None else csrf

        return Request(
            self.uid,
            self.token if token is None else token,
            csrf,
            {
                "csrf": csrf,
                "current_password": current,
                "new_password": new,
                "confirm_password": (
                    new if confirmation is None
                    else confirmation
                ),
            },
        )

    def change(self, **kwargs):
        return passwords.change_password(
            self.request(**kwargs)
        )

    @staticmethod
    def body(response):
        return json.loads(response.body)

    def user_row(self):
        return db.query(
            """SELECT password_hash,password_changed_at
               FROM users WHERE id=%s""",
            (self.uid,),
            one=True,
        )

    def session_exists(self, token):
        return bool(
            db.query(
                "SELECT token FROM sessions WHERE token=%s",
                (self.token_hash(token),),
                one=True,
            )
        )

    def attempts(self):
        row = db.query(
            """SELECT attempts
               FROM password_change_limits
               WHERE user_id=%s""",
            (self.uid,),
            one=True,
        )

        return row["attempts"] if row else 0

    def assert_error(self, response, code):
        self.assertEqual(
            self.body(response)["error"],
            code,
        )

    def test_initial_settings(self):
        response = passwords.get_password_settings(
            self.request()
        )

        result = self.body(response)

        self.assertTrue(result["can_change_password"])
        self.assertIsNone(result["password_changed_at"])
        self.assertEqual(result["min_length"], 12)
        self.assertTrue(result["revoke_other_sessions"])

    def test_anonymous_settings_denied(self):
        req = self.request()
        req.user = None

        with self.assertRaises(PermissionError):
            passwords.get_password_settings(req)

    def test_anonymous_change_denied(self):
        req = self.request()
        req.user = None

        with self.assertRaises(PermissionError):
            passwords.change_password(req)

    def test_invalid_csrf_denied(self):
        req = self.request()
        req.payload["csrf"] = "invalid"

        with self.assertRaises((PermissionError, ValueError)):
            passwords.change_password(req)

        self.assertEqual(self.attempts(), 0)

    def test_successful_change(self):
        response = self.change()

        self.assertEqual(response.status, "200 OK")
        self.assertTrue(self.body(response)["ok"])

        row = self.user_row()

        self.assertTrue(
            auth.verify_password(
                NEW, row["password_hash"]
            )
        )

        self.assertFalse(
            auth.verify_password(
                OLD, row["password_hash"]
            )
        )

        self.assertIsNotNone(
            row["password_changed_at"]
        )

    def test_current_session_preserved(self):
        self.assertEqual(
            self.change().status, "200 OK"
        )

        self.assertTrue(
            self.session_exists(self.token)
        )

    def test_other_session_revoked(self):
        response = self.change()

        self.assertEqual(response.status, "200 OK")
        self.assertEqual(
            self.body(response)["revoked_sessions"],
            1,
        )

        self.assertFalse(
            self.session_exists(self.other_token)
        )

    def test_foreign_session_preserved(self):
        self.assertEqual(
            self.change().status, "200 OK"
        )

        self.assertTrue(
            self.session_exists(self.foreign_token)
        )

    def test_wrong_current_password(self):
        response = self.change(
            current="Wrong sample password"
        )

        self.assert_error(
            response,
            "incorrect_current_password",
        )

        self.assertEqual(self.attempts(), 1)
        self.assertEqual(
            self.user_row()["password_hash"],
            self.old_hash,
        )

        self.assertTrue(
            self.session_exists(self.other_token)
        )

    def test_confirmation_mismatch(self):
        response = self.change(
            confirmation=OTHER
        )

        self.assert_error(
            response, "password_mismatch"
        )

        self.assertEqual(self.attempts(), 0)

    def test_common_password_rejected(self):
        response = self.change(
            new="password123456"
        )

        self.assert_error(
            response, "common_password"
        )

        self.assertEqual(self.attempts(), 0)

    def test_unchanged_password_rejected(self):
        response = self.change(new=OLD)

        self.assert_error(
            response, "password_unchanged"
        )

    def test_attempt_limit(self):
        for _ in range(5):
            response = self.change(
                current="Wrong sample password"
            )

            self.assert_error(
                response,
                "incorrect_current_password",
            )

        response = self.change()

        self.assertEqual(
            response.status,
            "429 Too Many Requests",
        )

        self.assertEqual(self.attempts(), 6)

        self.assertEqual(
            self.user_row()["password_hash"],
            self.old_hash,
        )

    def test_attempt_limit_expires(self):
        for _ in range(5):
            self.change(
                current="Wrong sample password"
            )

        db.execute(
            """UPDATE password_change_limits
               SET window_started =
                   now() - interval '16 minutes'
               WHERE user_id=%s""",
            (self.uid,),
        )

        self.assertEqual(
            self.change().status,
            "200 OK",
        )

        self.assertEqual(self.attempts(), 1)

    def test_revoked_session_denied(self):
        self.assertEqual(
            self.change().status, "200 OK"
        )

        with self.assertRaises(PermissionError):
            self.change(
                current=NEW,
                new=OTHER,
                token=self.other_token,
                csrf=self.other_csrf,
            )

    def test_foreign_session_denied(self):
        with self.assertRaises(PermissionError):
            self.change(
                token=self.foreign_token,
                csrf=self.foreign_csrf,
            )

    def test_expired_session_denied(self):
        db.execute(
            """UPDATE sessions
               SET expires_at =
                   now() - interval '1 minute'
               WHERE token=%s""",
            (self.token_hash(self.token),),
        )

        with self.assertRaises(PermissionError):
            self.change()

    def test_local_password_unavailable(self):
        db.execute(
            """UPDATE users
               SET password_hash=NULL
               WHERE id=%s""",
            (self.uid,),
        )

        response = self.change()

        self.assertEqual(
            response.status, "403 Forbidden"
        )

        self.assert_error(
            response,
            "local_password_unavailable",
        )

    def test_audit_event(self):
        self.assertEqual(
            self.change().status, "200 OK"
        )

        row = db.query(
            """SELECT action,event_data
               FROM audit_log
               WHERE actor_id=%s
                 AND action='user.password.change'""",
            (self.uid,),
            one=True,
        )

        self.assertIsNotNone(row)

        details = row["event_data"]

        if isinstance(details, str):
            details = json.loads(details)

        self.assertEqual(
            details, {"revoked_sessions": 1}
        )

    def test_atomic_rollback_on_audit_failure(self):
        with patch.object(
            passwords.audit,
            "log",
            side_effect=RuntimeError("test rollback"),
        ):
            with self.assertRaises(RuntimeError):
                self.change()

        row = self.user_row()

        self.assertEqual(
            row["password_hash"],
            self.old_hash,
        )

        self.assertIsNone(
            row["password_changed_at"]
        )

        self.assertTrue(
            self.session_exists(self.token)
        )

        self.assertTrue(
            self.session_exists(self.other_token)
        )

        self.assertEqual(self.attempts(), 0)

    def test_settings_after_change(self):
        self.assertEqual(
            self.change().status, "200 OK"
        )

        response = passwords.get_password_settings(
            self.request()
        )

        self.assertIsNotNone(
            self.body(response)["password_changed_at"]
        )

    def test_foreign_user_payload_rejected(self):
        req = self.request()

        req.payload["user_id"] = self.foreign_uid

        response = passwords.change_password(req)

        self.assert_error(
            response,
            "invalid_password_payload",
        )

        self.assertEqual(self.attempts(), 0)


if __name__ == "__main__":
    unittest.main()
