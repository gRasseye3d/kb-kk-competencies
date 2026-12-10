"""Isolated PDF handler authorization tests."""

import uuid
from types import SimpleNamespace
from unittest.mock import patch

from app.handlers import pdfs


USER = {
    "user_id": str(uuid.uuid4()),
    "csrf_token": "test-csrf-token",
}


def request(user=None, csrf="", origin=None):
    headers = {
        "x-csrf-token": csrf,
        "host": "example.test",
    }

    if origin is not None:
        headers["origin"] = origin

    return SimpleNamespace(
        user=user,
        headers=headers,
        environ={
            "CONTENT_TYPE": "multipart/form-data; boundary=test",
            "CONTENT_LENGTH": "100",
        },
    )


def expect_permission_error(label, callback):
    try:
        callback()
    except PermissionError:
        print("PASS:", label)
        return

    raise AssertionError("PermissionError expected: " + label)


def main():
    print("=== TEST 1: AUTHENTICATION REQUIRED ===")

    expect_permission_error(
        "unauthenticated upload",
        lambda: pdfs.upload_pdf(request()),
    )

    print("=== TEST 2: MISSING CSRF ===")

    expect_permission_error(
        "missing CSRF",
        lambda: pdfs.upload_pdf(request(user=USER)),
    )

    print("=== TEST 3: INVALID CSRF ===")

    expect_permission_error(
        "invalid CSRF",
        lambda: pdfs.upload_pdf(
            request(user=USER, csrf="wrong-token")
        ),
    )

    print("=== TEST 4: CROSS-ORIGIN UPLOAD ===")

    expect_permission_error(
        "cross-origin upload",
        lambda: pdfs.upload_pdf(
            request(
                user=USER,
                csrf=USER["csrf_token"],
                origin="https://evil.example",
            )
        ),
    )

    print("=== TEST 5: INVALID PDF ID ===")

    response = pdfs.get_pdf(
        request(user=USER),
        "invalid-uuid",
    )

    assert response.status == "404 Not Found"
    print("PASS: invalid UUID rejected")

    print("=== TEST 6: NONEXISTENT PDF ===")

    with patch.object(pdfs.db, "query", return_value=None):
        response = pdfs.get_pdf(
            request(user=USER),
            str(uuid.uuid4()),
        )

    assert response.status == "404 Not Found"
    print("PASS: nonexistent PDF rejected")

    print("=== TEST 7: UNAUTHENTICATED PDF ACCESS ===")

    expect_permission_error(
        "unauthenticated PDF access",
        lambda: pdfs.get_pdf(
            request(),
            str(uuid.uuid4()),
        ),
    )

    print("ALL PDF HANDLER TESTS PASSED")


if __name__ == "__main__":
    main()
