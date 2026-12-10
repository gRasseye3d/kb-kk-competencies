import unittest
from unittest.mock import patch

from app import article_types

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"


class ArticleTypeTests(unittest.TestCase):

    def test_omitted_new_article(self):
        self.assertIsNone(article_types.choose({}))

    def test_omitted_preserves_previous(self):
        with patch.object(article_types.db, "query") as query:
            self.assertEqual(
                article_types.choose({}, {"article_type_id": A}),
                A,
            )
            query.assert_not_called()

    def test_explicit_null_clears(self):
        with patch.object(article_types.db, "query") as query:
            self.assertIsNone(article_types.choose(
                {"article_type_id": None},
                {"article_type_id": A},
            ))
            query.assert_not_called()

    def test_unchanged_preserves_inactive(self):
        with patch.object(article_types.db, "query") as query:
            self.assertEqual(article_types.choose(
                {"article_type_id": A},
                {"article_type_id": A},
            ), A)
            query.assert_not_called()

    def test_active_type_selected(self):
        conn = object()

        with patch.object(
            article_types.db, "query",
            return_value={"id": B},
        ) as query:
            result = article_types.choose(
                {"article_type_id": B},
                {"article_type_id": A},
                conn=conn,
            )

            self.assertEqual(result, B)
            query.assert_called_once()

            args, kwargs = query.call_args
            self.assertIn("is_active", args[0])
            self.assertEqual(args[1], (B,))
            self.assertIs(kwargs["conn"], conn)

    def test_unknown_or_inactive_rejected(self):
        with patch.object(
            article_types.db, "query",
            return_value=None,
        ):
            with self.assertRaises(ValueError):
                article_types.choose({"article_type_id": B})

    def test_invalid_identifiers_rejected(self):
        with patch.object(article_types.db, "query") as query:
            for value in ("", "bad", 123, True, {}, []):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        article_types.choose({
                            "article_type_id": value,
                        })

            query.assert_not_called()

    def test_project_selected_type(self):
        self.assertEqual(article_types.project({
            "article_type_id": A,
            "article_type_name": "Инструкция",
            "other": "ignored",
        }), {
            "article_type_id": A,
            "article_type_name": "Инструкция",
        })

    def test_project_legacy_article(self):
        self.assertEqual(article_types.project({}), {
            "article_type_id": None,
            "article_type_name": None,
        })


if __name__ == "__main__":
    unittest.main()
