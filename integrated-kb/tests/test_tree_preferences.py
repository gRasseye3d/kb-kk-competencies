import json
import unittest

from contextlib import contextmanager
from unittest.mock import patch

from app.handlers import preferences as p
from app.router import Router


USER_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"


class Request:
    def __init__(self, data=None, authenticated=True):
        self.user = {
            "user_id": USER_ID,
            "csrf_token": "test-csrf",
            "roles": ["employee"],
        } if authenticated else None

        self.data = data if data is not None else {}

    def json(self):
        return self.data


@contextmanager
def transaction():
    yield object()


class TreePreferencesTests(unittest.TestCase):

    def test_routes_registered(self):
        router = Router()
        p.register(router)

        for method, handler in (
            ("GET", p.get_preferences),
            ("PUT", p.update_preferences),
        ):
            self.assertTrue(any(
                m == method
                and regex.match("/api/preferences")
                and fn == handler
                for m, regex, fn in router.routes
            ))

    def test_read_own_preferences(self):
        with patch.object(
            p.db, "query",
            return_value={"tree_view_mode": "classic"}
        ) as query:
            result = p.get_preferences(Request())

        self.assertEqual(
            json.loads(result.body),
            {"tree_view_mode": "classic"}
        )

        self.assertEqual(
            query.call_args.args[1],
            (USER_ID,)
        )

    def test_anonymous_read_denied(self):
        with patch.object(p.db, "query") as query:
            with self.assertRaises(PermissionError):
                p.get_preferences(
                    Request(authenticated=False)
                )

            query.assert_not_called()

    def test_missing_user_denied(self):
        with patch.object(
            p.db, "query", return_value=None
        ):
            with self.assertRaises(PermissionError):
                p.get_preferences(Request())

    def test_all_valid_modes(self):
        for mode in (
            "classic",
            "article_type",
            "competency",
        ):
            with self.subTest(mode=mode):
                with patch.object(
                    p.db, "transaction", transaction
                ), patch.object(
                    p.db, "execute", return_value=1
                ) as execute:

                    result = p.update_preferences(
                        Request({
                            "csrf": "test-csrf",
                            "tree_view_mode": mode,
                        })
                    )

                    self.assertEqual(
                        execute.call_args.args[1],
                        (mode, USER_ID)
                    )

                self.assertEqual(
                    json.loads(result.body),
                    {
                        "ok": True,
                        "tree_view_mode": mode,
                    }
                )

    def test_invalid_modes_denied(self):
        for mode in (
            None, "", True, 1, [],
            {}, "unknown", "CLASSIC",
            " classic ",
        ):
            with self.subTest(mode=mode):
                with patch.object(
                    p.db, "execute"
                ) as execute:
                    with self.assertRaises(ValueError):
                        p.update_preferences(
                            Request({
                                "csrf": "test-csrf",
                                "tree_view_mode": mode,
                            })
                        )

                    execute.assert_not_called()

    def test_foreign_user_override_denied(self):
        with patch.object(p.db, "execute") as execute:
            with self.assertRaises(ValueError):
                p.update_preferences(
                    Request({
                        "csrf": "test-csrf",
                        "tree_view_mode": "classic",
                        "user_id": OTHER_ID,
                    })
                )

            execute.assert_not_called()

    def test_invalid_csrf_denied(self):
        with patch.object(p.db, "execute") as execute:
            with self.assertRaises(PermissionError):
                p.update_preferences(
                    Request({
                        "csrf": "wrong",
                        "tree_view_mode": "classic",
                    })
                )

            execute.assert_not_called()

    def test_anonymous_update_denied(self):
        with patch.object(p.db, "execute") as execute:
            with self.assertRaises(PermissionError):
                p.update_preferences(
                    Request({
                        "csrf": "test-csrf",
                        "tree_view_mode": "classic",
                    }, authenticated=False)
                )

            execute.assert_not_called()

    def test_missing_mode_denied(self):
        with patch.object(p.db, "execute") as execute:
            with self.assertRaises(ValueError):
                p.update_preferences(
                    Request({"csrf": "test-csrf"})
                )

            execute.assert_not_called()

    def test_inactive_user_update_denied(self):
        with patch.object(
            p.db, "transaction", transaction
        ), patch.object(
            p.db, "execute", return_value=0
        ):
            with self.assertRaises(PermissionError):
                p.update_preferences(
                    Request({
                        "csrf": "test-csrf",
                        "tree_view_mode": "classic",
                    })
                )


if __name__ == "__main__":
    unittest.main()
