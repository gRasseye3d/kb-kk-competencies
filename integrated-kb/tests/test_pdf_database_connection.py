"""Read-only PostgreSQL connection test for the PDF module."""

import os
import re
from app import db


EXPECTED_DATABASE = os.environ.get("KB_PDF_TEST_DATABASE", "")


def main():
    from test_pg_testing_integration import guarded_dsn, verify_scratch_cursor
    guarded_dsn()
    if not re.fullmatch(r"kb_it_pdf_[a-z0-9_]+", EXPECTED_DATABASE):
        raise RuntimeError("Explicit disposable KB_PDF_TEST_DATABASE required")
    with db.transaction() as conn:
        with conn.cursor() as cur:
            verify_scratch_cursor(cur)
    print("=== TEST 1: DATABASE IDENTITY ===")

    result = db.query(
        "SELECT current_database() AS database_name",
        one=True,
    )

    database_name = result["database_name"]

    print("Connected database:", database_name)

    if database_name != EXPECTED_DATABASE:
        raise RuntimeError(
            "Unsafe database target: " + str(database_name)
        )

    print("PASS: connected to isolated test database")

    print("=== TEST 2: PDF TABLE ACCESS ===")

    result = db.query(
        "SELECT count(*) AS total FROM pdf_uploads",
        one=True,
    )

    assert result["total"] == 0

    print("PASS: PDF table accessible and empty")

    print("=== TEST 3: TRANSACTION CONNECTION ===")

    with db.transaction() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT current_database()"
            )
            database_name = cursor.fetchone()[0]

            if database_name != EXPECTED_DATABASE:
                raise RuntimeError(
                    "Unsafe transaction database: "
                    + str(database_name)
                )

    print("PASS: transaction uses isolated test database")

    print("ALL PDF DATABASE CONNECTION TESTS PASSED")


if __name__ == "__main__":
    main()
