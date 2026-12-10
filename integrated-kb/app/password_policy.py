"""Server-side policy for personal password changes."""

import unicodedata

MIN_LENGTH = 12
MAX_LENGTH = 128

COMMON_PASSWORDS = frozenset({
    "password1234",
    "password12345",
    "password123456",
    "123456789012",
    "1234567890123",
    "12345678901234",
    "1234567890123456",
    "123456789123",
    "qwerty123456",
    "qwerty12345678",
    "qwertyuiop123",
    "qwertyuiopasdf",
    "admin12345678",
    "administrator",
    "administrator123",
    "letmein123456",
    "iloveyou12345",
    "welcome12345",
    "welcome123456",
    "changeme1234",
    "changeme12345",
    "passw0rd1234",
    "пароль123456",
    "пароль12345678",
    "йцукен123456",
    "йцукенгшщз123",
})


# Local blocklist of common words and predictable variants.
_COMMON_ROOTS = (
    "password", "passwd", "passw0rd",
    "qwerty", "qwertyuiop", "admin",
    "administrator", "welcome", "letmein",
    "changeme", "iloveyou", "football",
    "computer", "internet", "dragon",
    "monkey", "sunshine", "princess",
    "пароль", "администратор", "йцукен",
    "йцукенгшщз", "привет", "любовь",
)

_COMMON_SUFFIXES = (
    "", "1", "12", "123", "1234",
    "12345", "123456", "1234567",
    "12345678", "123456789", "1234567890",
    "1111", "111111", "0000", "000000",
    "2024", "2025", "2026", "2027",
)

COMMON_PASSWORDS = COMMON_PASSWORDS.union(
    root + suffix + ending
    for root in _COMMON_ROOTS
    for suffix in _COMMON_SUFFIXES
    for ending in ("", "!", "@", "#", "!!", "!@#")
)

COMMON_PASSWORDS = COMMON_PASSWORDS.union(
    (sequence * 20)[:length]
    for sequence in (
        "0123456789", "1234567890",
        "9876543210", "123", "1234",
        "12345", "qwerty", "qwertyuiop",
        "asdf", "abcd", "abc123",
        "йцукен", "йцукенгшщз",
    )
    for length in range(12, 129)
)


def comparison_key(value):
    return unicodedata.normalize(
        "NFKC", value
    ).casefold()


def validate_new_password(
    password,
    confirmation,
    current_password,
    username="",
):
    if not all(
        isinstance(value, str)
        for value in (
            password,
            confirmation,
            current_password,
        )
    ):
        raise ValueError("invalid_password_fields")

    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError("invalid_password_length")

    try:
        password.encode("utf-8")
    except UnicodeError:
        raise ValueError("invalid_password_fields") from None

    if password != confirmation:
        raise ValueError("password_mismatch")

    if password == current_password:
        raise ValueError("password_unchanged")

    key = comparison_key(password).strip()

    if (
        not key
        or key in COMMON_PASSWORDS
        or len(set(key)) == 1
        or (
            username
            and key == comparison_key(username)
        )
    ):
        raise ValueError("common_password")
