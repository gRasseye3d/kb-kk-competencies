"""Opt-in real PostgreSQL concurrency tests for PDF imports."""

import os
import time
import unittest

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor

import test_pg_testing_integration as integration


@unittest.skipUnless(
    os.environ.get("DATABASE_URL")
    and os.environ.get("KB_IT_CONCURRENCY") == "1",
    "Requires an explicitly marked disposable database "
    "and KB_IT_CONCURRENCY=1",
)
class PDFImportConcurrencyPGTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        integration.PublishedTestApiIntegration.setUpClass.__func__(
            cls
        )

    @contextmanager
    def connection(self):
        """Open an independently verified database connection."""

        dsn = integration.guarded_dsn()

        conn = integration.psycopg2.connect(dsn)

        try:
            with conn.cursor() as cur:
                integration.verify_scratch_cursor(cur)

                cur.execute(
                    "SET lock_timeout = '8s'"
                )

                cur.execute(
                    "SET statement_timeout = '15s'"
                )

            conn.commit()

            yield conn

        finally:
            try:
                conn.rollback()
            finally:
                conn.close()

    def wait_for_blocker(
        self,
        observer,
        waiting_pid,
        blocking_pid,
        *,
        timeout=5.0,
    ):
        """Observe an actual PostgreSQL lock dependency."""

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            with observer.cursor() as cur:
                cur.execute(
                    """
                    SELECT %s = ANY(
                        pg_blocking_pids(%s)
                    )
                    """,
                    (blocking_pid, waiting_pid),
                )

                blocked = cur.fetchone()[0]

            if blocked:
                return

            time.sleep(0.02)

        self.fail(
            f"Backend {waiting_pid} did not wait "
            f"for backend {blocking_pid}"
        )

    def test_independent_connections(self):
        """Verify real independent PostgreSQL sessions."""

        with self.connection() as first:
            with self.connection() as second:

                self.assertNotEqual(
                    first.get_backend_pid(),
                    second.get_backend_pid(),
                )

                for conn in (first, second):
                    with conn.cursor() as cur:

                        integration.verify_scratch_cursor(
                            cur
                        )

                        cur.execute(
                            "SHOW lock_timeout"
                        )

                        self.assertEqual(
                            cur.fetchone()[0],
                            "8s",
                        )

    def test_lock_observer(self):
        """Verify the observer detects a real lock wait."""

        with self.connection() as blocker:
            with self.connection() as waiter:
                with self.connection() as observer:

                    observer.autocommit = True

                    blocking_pid = blocker.get_backend_pid()
                    waiting_pid = waiter.get_backend_pid()

                    self.assertNotEqual(
                        blocking_pid,
                        waiting_pid,
                    )

                    lock_key = 847630331

                    with blocker.cursor() as cur:
                        cur.execute(
                            "SELECT pg_advisory_xact_lock(%s)",
                            (lock_key,),
                        )

                    def acquire():
                        with waiter.cursor() as cur:
                            cur.execute(
                                "SELECT pg_advisory_xact_lock(%s)",
                                (lock_key,),
                            )
                        waiter.commit()
                        return True

                    with ThreadPoolExecutor(
                        max_workers=1
                    ) as pool:

                        future = pool.submit(acquire)

                        try:
                            self.wait_for_blocker(
                                observer,
                                waiting_pid,
                                blocking_pid,
                            )

                            self.assertFalse(
                                future.done()
                            )

                        finally:
                            blocker.rollback()

                        self.assertTrue(
                            future.result(timeout=10)
                        )



    @contextmanager
    def create_pdf_fixture(self):
        """Create committed synthetic PDF import data."""

        from uuid import uuid4

        suffix = uuid4().hex
        user_id = str(uuid4())
        pdf_id = str(uuid4())
        import_id = str(uuid4())

        with self.connection() as conn:
            with conn.cursor() as cur:

                cur.execute(
                    """
                    INSERT INTO departments (code, name)
                    VALUES (%s, %s)
                    RETURNING id
                    """,
                    (
                        "pdf_it_" + suffix[:12],
                        "PDF concurrency fixture",
                    ),
                )

                department_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO users (
                        id,
                        department_id,
                        email,
                        username,
                        display_name
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        user_id,
                        department_id,
                        suffix + "@example.invalid",
                        "pdf_" + suffix[:16],
                        "PDF concurrency user",
                    ),
                )

                # Create an independent space for this fixture.
                cur.execute(
                    """
                    INSERT INTO spaces (
                        space_key,
                        name,
                        owner_id,
                        visibility
                    )
                    VALUES (%s, %s, %s, 'private')
                    RETURNING id
                    """,
                    (
                        "PDF_IT_" + suffix,
                        "PDF concurrency space",
                        user_id,
                    ),
                )

                space_id = str(cur.fetchone()[0])

                cur.execute(
                    """
                    INSERT INTO pdf_uploads (
                        id,
                        uploaded_by,
                        filename,
                        storage_name,
                        byte_size,
                        checksum_sha256
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        pdf_id,
                        user_id,
                        "fixture.pdf",
                        pdf_id.replace("-", "") + ".pdf",
                        1024,
                        "a" * 64,
                    ),
                )

                cur.execute(
                    """
                    INSERT INTO pdf_imports (
                        id,
                        pdf_id,
                        space_id,
                        status,
                        revision,
                        title,
                        preview_html,
                        page_count,
                        finished_at
                    )
                    VALUES (
                        %s, %s, %s,
                        'ready', 3,
                        %s, %s, 1,
                        clock_timestamp()
                    )
                    """,
                    (
                        import_id,
                        pdf_id,
                        space_id,
                        "Concurrency fixture",
                        f'<div data-pdf-id="{pdf_id}"></div>',
                    ),
                )

            conn.commit()

        fixture = {
            "user_id": user_id,
            "space_id": space_id,
            "pdf_id": pdf_id,
            "import_id": import_id,
        }

        try:
            yield fixture

        finally:
            with self.connection() as conn:
                with conn.cursor() as cur:

                    cur.execute(
                        "DELETE FROM pdf_imports WHERE id = %s",
                        (import_id,),
                    )

                    cur.execute(
                        "DELETE FROM pdf_uploads WHERE id = %s",
                        (pdf_id,),
                    )

                    cur.execute(
                        "DELETE FROM spaces WHERE id = %s",
                        (space_id,),
                    )

                    cur.execute(
                        "DELETE FROM users WHERE id = %s",
                        (user_id,),
                    )

                    cur.execute(
                        "DELETE FROM departments WHERE id = %s",
                        (department_id,),
                    )

                conn.commit()

    def assert_material_lock_wait(
        self,
        *,
        table,
        material_key,
        change_revision=False,
        rollback=False,
    ):
        """Observe real row locking by the binding module."""

        from app import pdf_import_binding as binding

        if table not in ("pdf_imports", "pdf_uploads"):
            raise ValueError("Unexpected fixture table")

        with self.create_pdf_fixture() as fixture:
            with self.connection() as blocker:
                with self.connection() as waiter:
                    with self.connection() as observer:

                        observer.autocommit = True

                        import_id = fixture["import_id"]

                        blocking_pid = blocker.get_backend_pid()
                        waiting_pid = waiter.get_backend_pid()

                        with blocker.cursor() as cur:
                            cur.execute(
                                f"""
                                SELECT id
                                FROM {table}
                                WHERE id = %s
                                FOR UPDATE
                                """,
                                (fixture[material_key],),
                            )

                            self.assertIsNotNone(cur.fetchone())

                        def acquire():
                            try:
                                result = (
                                    binding.lock_import_materials(
                                        waiter,
                                        [import_id],
                                    )
                                )

                                waiter.commit()
                                return result

                            except BaseException:
                                waiter.rollback()
                                raise

                        with ThreadPoolExecutor(
                            max_workers=1
                        ) as pool:

                            future = pool.submit(acquire)

                            try:
                                self.wait_for_blocker(
                                    observer,
                                    waiting_pid,
                                    blocking_pid,
                                )

                                self.assertFalse(future.done())

                                if change_revision:
                                    with blocker.cursor() as cur:
                                        cur.execute(
                                            """
                                            UPDATE pdf_imports
                                            SET revision = revision + 1
                                            WHERE id = %s
                                            """,
                                            (import_id,),
                                        )

                                        self.assertEqual(
                                            cur.rowcount, 1
                                        )

                                if rollback:
                                    blocker.rollback()
                                else:
                                    blocker.commit()

                            finally:
                                blocker.rollback()

                            result = future.result(timeout=10)

                        self.assertEqual(
                            set(result),
                            {import_id},
                        )

                        expected_revision = (
                            4 if change_revision and not rollback
                            else 3
                        )

                        self.assertEqual(
                            result[import_id]["revision"],
                            expected_revision,
                        )

                        self.assertEqual(
                            result[import_id]["status"],
                            "ready",
                        )

                        self.assertIsNone(
                            result[import_id]["page_id"]
                        )

                        self.assertFalse(
                            result[import_id]["expired"]
                        )

                        with observer.cursor() as cur:
                            cur.execute(
                                """
                                SELECT revision
                                FROM pdf_imports
                                WHERE id = %s
                                """,
                                (import_id,),
                            )

                            self.assertEqual(
                                cur.fetchone()[0],
                                expected_revision,
                            )

    def test_import_row_lock_wait(self):
        """Binding waits for the import row lock."""

        self.assert_material_lock_wait(
            table="pdf_imports",
            material_key="import_id",
        )

    def test_original_pdf_row_lock_wait(self):
        """Binding waits for the original PDF row lock."""

        self.assert_material_lock_wait(
            table="pdf_uploads",
            material_key="pdf_id",
        )

    def test_revision_visible_after_commit(self):
        """Binding sees the committed revision after waiting."""

        self.assert_material_lock_wait(
            table="pdf_imports",
            material_key="import_id",
            change_revision=True,
        )

    def test_rollback_releases_lock_and_preserves_revision(self):
        """Rollback releases locks without persisting changes."""

        self.assert_material_lock_wait(
            table="pdf_imports",
            material_key="import_id",
            change_revision=True,
            rollback=True,
        )



    def assert_state_after_wait(
        self,
        *,
        mutation,
        expected_status,
        expected_expired,
        expected_revision,
    ):
        """Observe committed state after a real lock wait."""

        from app import pdf_import_binding as binding

        with self.create_pdf_fixture() as fixture:
            import_id = fixture["import_id"]

            with self.connection() as blocker:
                with self.connection() as waiter:
                    with self.connection() as observer:

                        observer.autocommit = True

                        with blocker.cursor() as cur:
                            cur.execute(
                                """
                                SELECT id
                                FROM pdf_imports
                                WHERE id = %s
                                FOR UPDATE
                                """,
                                (import_id,),
                            )

                            self.assertIsNotNone(
                                cur.fetchone()
                            )

                        def acquire():
                            try:
                                result = (
                                    binding.lock_import_materials(
                                        waiter,
                                        [import_id],
                                    )
                                )
                                waiter.commit()
                                return result
                            except BaseException:
                                waiter.rollback()
                                raise

                        with ThreadPoolExecutor(
                            max_workers=1
                        ) as pool:

                            future = pool.submit(acquire)

                            try:
                                self.wait_for_blocker(
                                    observer,
                                    waiter.get_backend_pid(),
                                    blocker.get_backend_pid(),
                                )

                                self.assertFalse(
                                    future.done()
                                )

                                with blocker.cursor() as cur:
                                    cur.execute(
                                        mutation,
                                        (import_id,),
                                    )

                                    self.assertEqual(
                                        cur.rowcount, 1
                                    )

                                blocker.commit()

                            finally:
                                blocker.rollback()

                            result = future.result(
                                timeout=10
                            )

                        job = result[import_id]

                        self.assertEqual(
                            job["status"],
                            expected_status,
                        )

                        self.assertEqual(
                            job["expired"],
                            expected_expired,
                        )

                        self.assertEqual(
                            job["revision"],
                            expected_revision,
                        )

                        self.assertIsNone(
                            job["page_id"]
                        )

    def test_cancelled_status_after_wait(self):
        """Binding observes committed cancellation."""

        self.assert_state_after_wait(
            mutation="""
                UPDATE pdf_imports
                SET status = 'cancelled',
                    revision = revision + 1,
                    preview_html = NULL,
                    updated_at = clock_timestamp()
                WHERE id = %s
            """,
            expected_status="cancelled",
            expected_expired=False,
            expected_revision=4,
        )

    def test_expiration_after_wait(self):
        """Binding observes an expired import."""

        self.assert_state_after_wait(
            mutation="""
                UPDATE pdf_imports
                SET created_at =
                        clock_timestamp()
                        - interval '2 hours',
                    expires_at =
                        clock_timestamp()
                        - interval '1 hour'
                WHERE id = %s
            """,
            expected_status="ready",
            expected_expired=True,
            expected_revision=3,
        )

    def test_multiple_imports_reverse_order(self):
        """Reverse input order does not break locking."""

        from app import pdf_import_binding as binding

        with self.create_pdf_fixture() as first:
            with self.create_pdf_fixture() as second:

                ids = sorted([
                    first["import_id"],
                    second["import_id"],
                ])

                with self.connection() as blocker:
                    with self.connection() as waiter:
                        with self.connection() as observer:

                            observer.autocommit = True

                            initial = (
                                binding.lock_import_materials(
                                    blocker,
                                    ids,
                                )
                            )

                            self.assertEqual(
                                set(initial),
                                set(ids),
                            )

                            def acquire():
                                try:
                                    result = (
                                        binding.lock_import_materials(
                                            waiter,
                                            list(reversed(ids)),
                                        )
                                    )
                                    waiter.commit()
                                    return result
                                except BaseException:
                                    waiter.rollback()
                                    raise

                            with ThreadPoolExecutor(
                                max_workers=1
                            ) as pool:

                                future = pool.submit(acquire)

                                try:
                                    self.wait_for_blocker(
                                        observer,
                                        waiter.get_backend_pid(),
                                        blocker.get_backend_pid(),
                                    )

                                    self.assertFalse(
                                        future.done()
                                    )

                                    blocker.commit()

                                finally:
                                    blocker.rollback()

                                result = future.result(
                                    timeout=10
                                )

                            self.assertEqual(
                                set(result),
                                set(ids),
                            )

                            for job in result.values():
                                self.assertEqual(
                                    job["status"], "ready"
                                )

                                self.assertEqual(
                                    job["revision"], 3
                                )

                                self.assertIsNone(
                                    job["page_id"]
                                )

    def test_binding_read_preserves_metadata(self):
        """Locking does not mutate persisted metadata."""

        from app import pdf_import_binding as binding

        with self.create_pdf_fixture() as fixture:

            import_id = fixture["import_id"]

            def snapshot(conn):
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT to_jsonb(i), to_jsonb(p)
                        FROM pdf_imports AS i
                        JOIN pdf_uploads AS p
                            ON p.id = i.pdf_id
                        WHERE i.id = %s
                        """,
                        (import_id,),
                    )

                    return cur.fetchone()

            with self.connection() as conn:
                before = snapshot(conn)

                self.assertIsNotNone(before)

                result = binding.lock_import_materials(
                    conn,
                    [import_id],
                )

                self.assertEqual(
                    set(result),
                    {import_id},
                )

                self.assertEqual(
                    snapshot(conn),
                    before,
                )

                conn.commit()

            with self.connection() as observer:
                self.assertEqual(
                    snapshot(observer),
                    before,
                )


if __name__ == "__main__":
    unittest.main()
