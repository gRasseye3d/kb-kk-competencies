import unittest

from app import auth
from app.password_policy import (
    COMMON_PASSWORDS,
    validate_new_password,
)


class PasswordPolicyTests(unittest.TestCase):

    def validate(self, new, confirmation=None,
                 current="Old sample passphrase",
                 username="employee"):
        validate_new_password(
            new,
            new if confirmation is None else confirmation,
            current,
            username,
        )

    def test_valid_password(self):
        self.validate("River forest lantern 47")

    def test_minimum_length(self):
        self.validate("Lantern 4729")

    def test_maximum_length(self):
        self.validate("Ab7!" * 32)

    def test_short_password(self):
        with self.assertRaisesRegex(
            ValueError, "invalid_password_length"
        ):
            self.validate("short")

    def test_long_password(self):
        with self.assertRaisesRegex(
            ValueError, "invalid_password_length"
        ):
            self.validate("Ab7!" * 33)

    def test_confirmation_mismatch(self):
        with self.assertRaisesRegex(
            ValueError, "password_mismatch"
        ):
            self.validate(
                "River forest lantern 47",
                "Different passphrase"
            )

    def test_unchanged_password(self):
        with self.assertRaisesRegex(
            ValueError, "password_unchanged"
        ):
            self.validate("Old sample passphrase")

    def test_common_password(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate("password123456")

    def test_common_password_case(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate("PASSWORD123456")

    def test_predictable_variant(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate("Administrator2026!")

    def test_numeric_sequence(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate("12345678901234567890")

    def test_repeated_character(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate("aaaaaaaaaaaa")

    def test_username_password(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate(
                "employee_long_name",
                username="employee_long_name"
            )

    def test_whitespace_only(self):
        with self.assertRaisesRegex(
            ValueError, "common_password"
        ):
            self.validate(" " * 12)

    def test_unicode_password(self):
        self.validate("Лесной фонарь 47")

    def test_invalid_unicode(self):
        with self.assertRaisesRegex(
            ValueError, "invalid_password_fields"
        ):
            self.validate("Lantern forest \ud800")

    def test_invalid_types(self):
        with self.assertRaisesRegex(
            ValueError, "invalid_password_fields"
        ):
            self.validate(123456789012)

    def test_expanded_blocklist(self):
        self.assertGreater(len(COMMON_PASSWORDS), 1000)

    def test_password_hash_compatibility(self):
        value = auth.hash_password("River forest lantern 47")
        self.assertTrue(
            auth.verify_password(
                "River forest lantern 47", value
            )
        )
        self.assertFalse(
            auth.verify_password(
                "Wrong passphrase", value
            )
        )

    def test_malformed_login_password(self):
        value = auth.hash_password("Test sample password")

        for invalid in (None, 123, [], {}, True):
            with self.subTest(invalid=invalid):
                self.assertFalse(
                    auth.verify_password(invalid, value)
                )


if __name__ == "__main__":
    unittest.main()
