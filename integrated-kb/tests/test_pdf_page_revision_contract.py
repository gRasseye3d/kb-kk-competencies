"""Tests for extracting PDF import revisions from article payloads."""

import io
import unittest

from unittest.mock import patch

from app.handlers import pages
from app import router


IMPORT_ID = "550e8400-e29b-41d4-a716-446655440000"
SECOND_IMPORT_ID = "550e8400-e29b-41d4-a716-446655440001"

FIELD = "pdf_import_revisions"


class PDFPageRevisionContractTests(unittest.TestCase):

    def test_missing_field_defaults_to_empty_map(self):
        self.assertEqual(
            pages._pdf_import_revisions({}),
            {},
        )

    def test_legacy_article_payload(self):
        payload = {
            "title": "Ordinary article",
            "content": "<p>Article content</p>",
            "labels": [],
        }

        self.assertEqual(
            pages._pdf_import_revisions(payload),
            {},
        )

    def test_explicit_empty_map(self):
        self.assertEqual(
            pages._pdf_import_revisions({FIELD: {}}),
            {},
        )

    def test_single_import_revision(self):
        revisions = {IMPORT_ID: 3}

        self.assertEqual(
            pages._pdf_import_revisions({
                FIELD: revisions,
            }),
            revisions,
        )

    def test_multiple_import_revisions(self):
        revisions = {
            IMPORT_ID: 3,
            SECOND_IMPORT_ID: 7,
        }

        self.assertEqual(
            pages._pdf_import_revisions({
                FIELD: revisions,
            }),
            revisions,
        )

    def test_minimum_revision(self):
        self.assertEqual(
            pages._pdf_import_revisions({
                FIELD: {IMPORT_ID: 0},
            }),
            {IMPORT_ID: 0},
        )

    def test_maximum_revision(self):
        self.assertEqual(
            pages._pdf_import_revisions({
                FIELD: {IMPORT_ID: 2147483647},
            }),
            {IMPORT_ID: 2147483647},
        )

    def test_payload_is_not_modified(self):
        revisions = {IMPORT_ID: 3}

        payload = {
            "title": "PDF article",
            FIELD: revisions,
        }

        result = pages._pdf_import_revisions(payload)

        self.assertIsNot(result, revisions)

        result[IMPORT_ID] = 9

        self.assertEqual(payload, {
            "title": "PDF article",
            FIELD: {IMPORT_ID: 3},
        })

    def test_explicit_null_is_rejected(self):
        with self.assertRaises(ValueError):
            pages._pdf_import_revisions({
                FIELD: None,
            })

    def test_invalid_field_types(self):
        for value in (
            [],
            [IMPORT_ID],
            "",
            "invalid",
            0,
            3.0,
            True,
            False,
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    pages._pdf_import_revisions({
                        FIELD: value,
                    })

    def test_invalid_import_identifiers(self):
        for identifier in (
            "",
            "invalid",
            IMPORT_ID.upper(),
            IMPORT_ID.replace("-", ""),
            "{" + IMPORT_ID + "}",
            " " + IMPORT_ID,
            123,
        ):
            with self.subTest(identifier=identifier):
                with self.assertRaises(ValueError):
                    pages._pdf_import_revisions({
                        FIELD: {identifier: 3},
                    })

    def test_invalid_revision_values(self):
        for revision in (
            -1,
            2147483648,
            True,
            False,
            "3",
            3.0,
            None,
            [],
            {},
        ):
            with self.subTest(revision=revision):
                with self.assertRaises(ValueError):
                    pages._pdf_import_revisions({
                        FIELD: {IMPORT_ID: revision},
                    })

    def test_mixed_valid_and_invalid_revisions(self):
        with self.assertRaises(ValueError):
            pages._pdf_import_revisions({
                FIELD: {
                    IMPORT_ID: 3,
                    SECOND_IMPORT_ID: -1,
                },
            })

    def test_existing_validator_is_reused(self):
        revisions = {IMPORT_ID: 3}

        normalized = {IMPORT_ID: 3}

        with patch.object(
            pages.pdf_import_binding,
            "normalize_import_revisions",
            return_value=normalized,
        ) as validator:

            result = pages._pdf_import_revisions({
                FIELD: revisions,
            })

        validator.assert_called_once_with(revisions)

        self.assertIs(result, normalized)

    def test_missing_field_uses_existing_validator(self):
        with patch.object(
            pages.pdf_import_binding,
            "normalize_import_revisions",
            return_value={},
        ) as validator:

            result = pages._pdf_import_revisions({})

        validator.assert_called_once_with({})

        self.assertEqual(result, {})

    def parse_request(self, raw):
        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/api/pages",
            "QUERY_STRING": "",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(raw)),
            "wsgi.input": io.BytesIO(raw),
        }

        with patch.object(
            router,
            "current_user",
            return_value=None,
        ):
            request = router.Request(environ)

            return request.json()

    def test_real_json_request(self):
        raw = (
            '{"pdf_import_revisions":'
            '{"' + IMPORT_ID + '":3}}'
        ).encode("utf-8")

        payload = self.parse_request(raw)

        self.assertEqual(
            pages._pdf_import_revisions(payload),
            {IMPORT_ID: 3},
        )

    def test_duplicate_import_json_key_is_rejected(self):
        raw = (
            '{"pdf_import_revisions":{'
            '"' + IMPORT_ID + '":3,'
            '"' + IMPORT_ID + '":4}}'
        ).encode("utf-8")

        with self.assertRaisesRegex(
            ValueError,
            "Duplicate JSON key",
        ):
            self.parse_request(raw)

    def test_duplicate_revision_field_is_rejected(self):
        raw = (
            b'{"pdf_import_revisions":{},'
            b'"pdf_import_revisions":{}}'
        )

        with self.assertRaisesRegex(
            ValueError,
            "Duplicate JSON key",
        ):
            self.parse_request(raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
