"""Real PostgreSQL tests for permanent PDF import binding."""

import os
import unittest

from contextlib import contextmanager
from uuid import uuid4

from psycopg2.extensions import TRANSACTION_STATUS_IDLE

import test_pg_pdf_import_concurrency as infrastructure

from app import pdf_import_binding as binding


@unittest.skipUnless(
    os.environ.get("DATABASE_URL")
    and os.environ.get("KB_IT_CONCURRENCY") == "1",
    "Requires an explicitly marked disposable database "
    "and KB_IT_CONCURRENCY=1",
)
class PermanentPDFBindingPGTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        infrastructure.PDFImportConcurrencyPGTests.setUpClass.__func__(
            cls
        )

    connection = (
        infrastructure.PDFImportConcurrencyPGTests.connection
    )

    create_pdf_fixture = (
        infrastructure.PDFImportConcurrencyPGTests.create_pdf_fixture
    )

    @contextmanager
    def article_fixture(self, *, with_image=False):

        with self.create_pdf_fixture() as fixture:

            fixture = dict(fixture)

            page_id = str(uuid4())
            second_page_id = str(uuid4())
            image_id = str(uuid4())

            user_id = fixture["user_id"]
            space_id = fixture["space_id"]
            import_id = fixture["import_id"]
            pdf_id = fixture["pdf_id"]

            html = (
                f'<div data-pdf-id="{pdf_id}"></div>'
            )

            with self.connection() as conn:

                with conn.cursor() as cur:

                    for current_id in (
                        page_id,
                        second_page_id,
                    ):
                        cur.execute(
                            """
                            INSERT INTO pages (
                                id,
                                space_id,
                                title,
                                created_by,
                                updated_by
                            )
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                current_id,
                                space_id,
                                "PDF binding test page",
                                user_id,
                                user_id,
                            ),
                        )

                        cur.execute(
                            """
                            INSERT INTO page_permissions (
                                page_id,
                                user_id,
                                permission
                            )
                            VALUES (%s, %s, 'admin')
                            """,
                            (current_id, user_id),
                        )

                    if with_image:

                        cur.execute(
                            """
                            INSERT INTO pdf_import_images (
                                id,
                                import_id,
                                source_filename,
                                storage_name,
                                width,
                                height,
                                byte_size,
                                checksum_sha256
                            )
                            VALUES (
                                %s, %s, %s, %s,
                                32, 32, 1024, %s
                            )
                            """,
                            (
                                image_id,
                                import_id,
                                "b" * 64 + ".png",
                                image_id.replace("-", "") + ".png",
                                "b" * 64,
                            ),
                        )

                        html += (
                            f'<img src="/api/pdf-images/{image_id}">'
                        )

                        cur.execute(
                            """
                            UPDATE pdf_imports
                            SET preview_html = %s
                            WHERE id = %s
                            """,
                            (html, import_id),
                        )

                conn.commit()

            fixture.update(
                {
                    "page_id": page_id,
                    "second_page_id": second_page_id,
                    "image_id": image_id if with_image else None,
                    "html": html,
                    "user": {
                        "user_id": user_id,
                        "roles": ["admin"],
                    },
                }
            )

            try:
                yield fixture

            finally:

                with self.connection() as conn:

                    with conn.cursor() as cur:

                        cur.execute(
                            """
                            DELETE FROM pdf_import_images
                            WHERE import_id = %s
                            """,
                            (import_id,),
                        )

                        cur.execute(
                            """
                            UPDATE pdf_uploads
                            SET page_id = NULL
                            WHERE id = %s
                            """,
                            (pdf_id,),
                        )

                        cur.execute(
                            """
                            DELETE FROM pages
                            WHERE id = ANY(%s::uuid[])
                            """,
                            ([page_id, second_page_id],),
                        )

                    conn.commit()

    def bind(
        self,
        conn,
        fixture,
        *,
        html=None,
        revisions=None,
        page_id=None,
    ):

        if html is None:
            html = fixture["html"]

        if revisions is None:
            revisions = {
                fixture["import_id"]: 3,
            }

        if page_id is None:
            page_id = fixture["page_id"]

        return binding.bind_page_imports(
            conn,
            fixture["user"],
            page_id,
            fixture["space_id"],
            html,
            revisions,
        )

    def snapshot(self, conn, fixture):

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    i.status,
                    i.revision,
                    p.page_id::text,
                    i.preview_html,
                    i.title,
                    i.page_count,
                    i.warnings,
                    i.scan_candidates,
                    i.excluded_scan_pages
                FROM pdf_imports AS i
                JOIN pdf_uploads AS p
                    ON p.id = i.pdf_id
                WHERE i.id = %s
                """,
                (fixture["import_id"],),
            )

            row = cur.fetchone()

            self.assertIsNotNone(row)

            return row

    def assert_ready(self, conn, fixture):

        state = self.snapshot(conn, fixture)

        self.assertEqual(
            state[:3],
            ("ready", 3, None),
        )

    def assert_saved(self, conn, fixture):

        state = self.snapshot(conn, fixture)

        self.assertEqual(
            state[:3],
            (
                "saved",
                4,
                fixture["page_id"],
            ),
        )

    def test_ordinary_article(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                result = self.bind(
                    conn,
                    fixture,
                    html="<p>Ordinary article</p>",
                    revisions={},
                )

                self.assertEqual(result, [])

                conn.commit()

            with self.connection() as observer:

                self.assert_ready(
                    observer,
                    fixture,
                )

    def test_ordinary_pdf_attachment(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        DELETE FROM pdf_imports
                        WHERE id = %s
                        """,
                        (fixture["import_id"],),
                    )

                result = self.bind(
                    conn,
                    fixture,
                    revisions={},
                )

                self.assertEqual(result, [])

                conn.commit()

            with self.connection() as observer:

                with observer.cursor() as cur:

                    cur.execute(
                        """
                        SELECT page_id::text
                        FROM pdf_uploads
                        WHERE id = %s
                        """,
                        (fixture["pdf_id"],),
                    )

                    self.assertEqual(
                        cur.fetchone()[0],
                        fixture["page_id"],
                    )

    def test_permanent_binding(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                self.assert_ready(conn, fixture)

                result = self.bind(conn, fixture)

                self.assertEqual(
                    result,
                    [fixture["import_id"]],
                )

                self.assert_saved(conn, fixture)

                conn.commit()

            with self.connection() as observer:

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_metadata_preserved(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                before = self.snapshot(
                    conn,
                    fixture,
                )

                self.bind(conn, fixture)

                conn.commit()

            with self.connection() as observer:

                after = self.snapshot(
                    observer,
                    fixture,
                )

                self.assertEqual(
                    after[3:],
                    before[3:],
                )

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_repeat_binding(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                self.bind(conn, fixture)

                conn.commit()

            with self.connection() as conn:

                result = self.bind(
                    conn,
                    fixture,
                    revisions={},
                )

                self.assertEqual(result, [])

                self.assert_saved(conn, fixture)

                conn.commit()

            with self.connection() as observer:

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_image_metadata_preserved(self):

        with self.article_fixture(
            with_image=True
        ) as fixture:

            def image_snapshot(conn):

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        SELECT to_jsonb(img)
                        FROM pdf_import_images AS img
                        WHERE id = %s
                        """,
                        (fixture["image_id"],),
                    )

                    row = cur.fetchone()

                    self.assertIsNotNone(row)

                    return row[0]

            with self.connection() as conn:

                before = image_snapshot(conn)

                result = self.bind(conn, fixture)

                self.assertEqual(
                    result,
                    [fixture["import_id"]],
                )

                conn.commit()

            with self.connection() as observer:

                self.assertEqual(
                    image_snapshot(observer),
                    before,
                )

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_foreign_page_denied(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                self.bind(conn, fixture)

                conn.commit()

            with self.connection() as conn:

                with self.assertRaises(
                    PermissionError
                ):
                    self.bind(
                        conn,
                        fixture,
                        revisions={},
                        page_id=fixture["second_page_id"],
                    )

                conn.rollback()

            with self.connection() as observer:

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_stale_revision_denied(self):

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                with self.assertRaises(
                    binding.ImportRevisionConflict
                ):
                    self.bind(
                        conn,
                        fixture,
                        revisions={
                            fixture["import_id"]: 2,
                        },
                    )

                conn.rollback()

            with self.connection() as observer:

                self.assert_ready(
                    observer,
                    fixture,
                )



    def test_multiple_imports(self):
        """Bind two imports belonging to one user and space."""

        with self.article_fixture() as fixture:

            second_pdf_id = str(uuid4())
            second_import_id = str(uuid4())

            second_html = (
                f'<div data-pdf-id="{second_pdf_id}"></div>'
            )

            with self.connection() as conn:

                with conn.cursor() as cur:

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
                            second_pdf_id,
                            fixture["user_id"],
                            "second-fixture.pdf",
                            second_pdf_id.replace("-", "") + ".pdf",
                            1024,
                            "c" * 64,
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
                            second_import_id,
                            second_pdf_id,
                            fixture["space_id"],
                            "Second PDF fixture",
                            second_html,
                        ),
                    )

                conn.commit()

            try:

                expected_ids = sorted([
                    fixture["import_id"],
                    second_import_id,
                ])

                combined_html = (
                    second_html + fixture["html"]
                )

                revisions = {
                    second_import_id: 3,
                    fixture["import_id"]: 3,
                }

                with self.connection() as conn:

                    result = self.bind(
                        conn,
                        fixture,
                        html=combined_html,
                        revisions=revisions,
                    )

                    self.assertEqual(
                        result,
                        expected_ids,
                    )

                    conn.commit()

                with self.connection() as observer:

                    with observer.cursor() as cur:

                        cur.execute(
                            """
                            SELECT
                                i.id::text,
                                i.status,
                                i.revision,
                                p.page_id::text
                            FROM pdf_imports AS i
                            JOIN pdf_uploads AS p
                                ON p.id = i.pdf_id
                            WHERE i.id = ANY(%s::uuid[])
                            ORDER BY i.id
                            """,
                            (expected_ids,),
                        )

                        rows = cur.fetchall()

                    self.assertEqual(
                        rows,
                        [
                            (
                                import_id,
                                "saved",
                                4,
                                fixture["page_id"],
                            )
                            for import_id in expected_ids
                        ],
                    )

            finally:

                with self.connection() as conn:

                    with conn.cursor() as cur:

                        cur.execute(
                            """
                            DELETE FROM pdf_imports
                            WHERE id = %s
                            """,
                            (second_import_id,),
                        )

                        cur.execute(
                            """
                            DELETE FROM pdf_uploads
                            WHERE id = %s
                            """,
                            (second_pdf_id,),
                        )

                    conn.commit()

    def test_expired_import_denied(self):
        """An expired ready import cannot become permanent."""
        from app.pdf_import_binding import ImportRevisionConflict

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pdf_imports
                        SET created_at =
                                clock_timestamp() - interval '2 hours',
                            expires_at =
                                clock_timestamp() - interval '1 hour'
                        WHERE id = %s
                        """,
                        (fixture["import_id"],),
                    )

                    self.assertEqual(cur.rowcount, 1)

                conn.commit()

            with self.connection() as conn:

                before = self.snapshot(
                    conn,
                    fixture,
                )

                with self.assertRaises(ImportRevisionConflict):

                    self.bind(
                        conn,
                        fixture,
                    )

                conn.rollback()

            with self.connection() as observer:

                self.assertEqual(
                    self.snapshot(observer, fixture),
                    before,
                )

                self.assert_ready(
                    observer,
                    fixture,
                )

                with observer.cursor() as cur:

                    cur.execute(
                        """
                        SELECT expires_at <= clock_timestamp()
                        FROM pdf_imports
                        WHERE id = %s
                        """,
                        (fixture["import_id"],),
                    )

                    self.assertTrue(
                        cur.fetchone()[0]
                    )



    def test_rollback_after_successful_binding(self):
        """A caller rollback must undo permanent binding."""

        with self.article_fixture(
            with_image=True
        ) as fixture:

            with self.connection() as conn:

                before = self.snapshot(
                    conn,
                    fixture,
                )

                result = self.bind(
                    conn,
                    fixture,
                )

                self.assertEqual(
                    result,
                    [fixture["import_id"]],
                )

                self.assert_saved(
                    conn,
                    fixture,
                )

                conn.rollback()

            with self.connection() as observer:

                self.assertEqual(
                    self.snapshot(observer, fixture),
                    before,
                )

                self.assert_ready(
                    observer,
                    fixture,
                )

                with observer.cursor() as cur:

                    cur.execute(
                        """
                        SELECT import_id::text
                        FROM pdf_import_images
                        WHERE id = %s
                        """,
                        (fixture["image_id"],),
                    )

                    self.assertEqual(
                        cur.fetchone()[0],
                        fixture["import_id"],
                    )

    def test_uncommitted_binding_is_invisible(self):
        """Other connections must not see uncommitted binding."""

        with self.article_fixture() as fixture:

            with self.connection() as writer:

                self.bind(
                    writer,
                    fixture,
                )

                self.assert_saved(
                    writer,
                    fixture,
                )

                with self.connection() as observer:

                    self.assert_ready(
                        observer,
                        fixture,
                    )

                writer.commit()

            with self.connection() as observer:

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_retry_after_rollback(self):
        """A rolled-back import must remain reusable."""

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                self.bind(
                    conn,
                    fixture,
                )

                self.assert_saved(
                    conn,
                    fixture,
                )

                conn.rollback()

            with self.connection() as conn:

                self.assert_ready(
                    conn,
                    fixture,
                )

                result = self.bind(
                    conn,
                    fixture,
                )

                self.assertEqual(
                    result,
                    [fixture["import_id"]],
                )

                conn.commit()

            with self.connection() as observer:

                self.assert_saved(
                    observer,
                    fixture,
                )

    def test_rollback_after_attachment_mutation(self):
        """Undo attachment binding if the final update fails."""

        from unittest.mock import patch

        with self.article_fixture() as fixture:

            with self.connection() as conn:

                before = self.snapshot(
                    conn,
                    fixture,
                )

                original_query = binding.db.query

                failure_observed = []

                def fail_final_update(
                    sql,
                    *args,
                    **kwargs,
                ):

                    if (
                        "UPDATE pdf_imports AS i" in sql
                        and "status = 'saved'" in sql
                    ):

                        state = self.snapshot(
                            conn,
                            fixture,
                        )

                        self.assertEqual(
                            state[:3],
                            (
                                "ready",
                                3,
                                fixture["page_id"],
                            ),
                        )

                        failure_observed.append(True)

                        return None

                    return original_query(
                        sql,
                        *args,
                        **kwargs,
                    )

                with patch.object(
                    binding.db,
                    "query",
                    side_effect=fail_final_update,
                ):

                    with self.assertRaises(
                        binding.ImportRevisionConflict
                    ):

                        self.bind(
                            conn,
                            fixture,
                        )

                self.assertEqual(
                    failure_observed,
                    [True],
                )

                conn.rollback()

            with self.connection() as observer:

                self.assertEqual(
                    self.snapshot(observer, fixture),
                    before,
                )

                self.assert_ready(
                    observer,
                    fixture,
                )



    def test_rollback_multiple_imports(self):
        """A real SQL error must undo both import bindings."""

        from unittest.mock import patch

        with self.article_fixture() as fixture:

            second_pdf_id = str(uuid4())
            second_import_id = str(uuid4())

            second_html = (
                f'<div data-pdf-id="{second_pdf_id}"></div>'
            )

            with self.connection() as conn:
                with conn.cursor() as cur:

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
                            second_pdf_id,
                            fixture["user_id"],
                            "rollback-second.pdf",
                            second_pdf_id.replace("-", "") + ".pdf",
                            1024,
                            "d" * 64,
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
                            second_import_id,
                            second_pdf_id,
                            fixture["space_id"],
                            "Rollback second import",
                            second_html,
                        ),
                    )

                conn.commit()

            ids = sorted([
                fixture["import_id"],
                second_import_id,
            ])

            def states(conn):

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        SELECT
                            i.id::text,
                            i.status,
                            i.revision,
                            p.page_id::text
                        FROM pdf_imports AS i
                        JOIN pdf_uploads AS p
                            ON p.id = i.pdf_id
                        WHERE i.id = ANY(%s::uuid[])
                        ORDER BY i.id
                        """,
                        (ids,),
                    )

                    return cur.fetchall()

            try:

                with self.connection() as conn:

                    before = states(conn)

                    self.assertEqual(
                        before,
                        [
                            (import_id, "ready", 3, None)
                            for import_id in ids
                        ],
                    )

                    original_query = binding.db.query
                    completed = []
                    failure_observed = []

                    def fail_second_update(
                        sql,
                        *args,
                        **kwargs,
                    ):

                        if (
                            "UPDATE pdf_imports AS i" in sql
                            and "status = 'saved'" in sql
                        ):

                            import_id = args[0][0]

                            if completed:

                                self.assertEqual(
                                    completed,
                                    [ids[0]],
                                )

                                self.assertEqual(
                                    import_id,
                                    ids[1],
                                )

                                self.assertEqual(
                                    states(conn),
                                    [
                                        (
                                            ids[0],
                                            "saved",
                                            4,
                                            fixture["page_id"],
                                        ),
                                        (
                                            ids[1],
                                            "ready",
                                            3,
                                            fixture["page_id"],
                                        ),
                                    ],
                                )

                                failure_observed.append(True)

                                # Generate a real PostgreSQL error.
                                with conn.cursor() as cur:
                                    cur.execute("SELECT 1 / 0")

                            result = original_query(
                                sql,
                                *args,
                                **kwargs,
                            )

                            self.assertIsNotNone(result)

                            completed.append(import_id)

                            return result

                        return original_query(
                            sql,
                            *args,
                            **kwargs,
                        )

                    with patch.object(
                        binding.db,
                        "query",
                        side_effect=fail_second_update,
                    ):

                        with self.assertRaises(
                            infrastructure.integration.psycopg2.errors.DivisionByZero
                        ):

                            self.bind(
                                conn,
                                fixture,
                                html=(
                                    second_html
                                    + fixture["html"]
                                ),
                                revisions={
                                    import_id: 3
                                    for import_id in ids
                                },
                            )

                    self.assertEqual(
                        completed,
                        [ids[0]],
                    )

                    self.assertEqual(
                        failure_observed,
                        [True],
                    )

                    conn.rollback()

                with self.connection() as observer:

                    self.assertEqual(
                        states(observer),
                        before,
                    )

            finally:

                with self.connection() as conn:
                    with conn.cursor() as cur:

                        cur.execute(
                            """
                            DELETE FROM pdf_imports
                            WHERE id = %s
                            """,
                            (second_import_id,),
                        )

                        cur.execute(
                            """
                            DELETE FROM pdf_uploads
                            WHERE id = %s
                            """,
                            (second_pdf_id,),
                        )

                    conn.commit()

    def test_rollback_new_article(self):
        """Rollback a new article and its PDF binding together."""

        import json

        with self.article_fixture() as fixture:

            new_page_id = str(uuid4())

            try:

                with self.connection() as conn:

                    before = self.snapshot(
                        conn,
                        fixture,
                    )

                    with conn.cursor() as cur:

                        cur.execute(
                            """
                            INSERT INTO pages (
                                id,
                                space_id,
                                title,
                                created_by,
                                updated_by,
                                current_version
                            )
                            VALUES (%s, %s, %s, %s, %s, 1)
                            """,
                            (
                                new_page_id,
                                fixture["space_id"],
                                "Atomic new article",
                                fixture["user_id"],
                                fixture["user_id"],
                            ),
                        )

                        cur.execute(
                            """
                            INSERT INTO page_permissions (
                                page_id,
                                user_id,
                                permission
                            )
                            VALUES (%s, %s, 'admin')
                            """,
                            (
                                new_page_id,
                                fixture["user_id"],
                            ),
                        )

                        cur.execute(
                            """
                            INSERT INTO page_revisions (
                                page_id,
                                version,
                                title,
                                content,
                                editor_id
                            )
                            VALUES (%s, 1, %s, %s::jsonb, %s)
                            """,
                            (
                                new_page_id,
                                "Atomic new article",
                                json.dumps({
                                    "html": fixture["html"],
                                }),
                                fixture["user_id"],
                            ),
                        )

                    result = self.bind(
                        conn,
                        fixture,
                        page_id=new_page_id,
                    )

                    self.assertEqual(
                        result,
                        [fixture["import_id"]],
                    )

                    self.assertEqual(
                        self.snapshot(conn, fixture)[:3],
                        ("saved", 4, new_page_id),
                    )

                    conn.rollback()

                with self.connection() as observer:

                    self.assertEqual(
                        self.snapshot(observer, fixture),
                        before,
                    )

                    with observer.cursor() as cur:

                        for table, column in (
                            ("pages", "id"),
                            ("page_revisions", "page_id"),
                            ("page_permissions", "page_id"),
                        ):

                            cur.execute(
                                f"SELECT count(*) FROM {table} "
                                f"WHERE {column} = %s",
                                (new_page_id,),
                            )

                            self.assertEqual(
                                cur.fetchone()[0],
                                0,
                            )

            finally:

                # Defensive cleanup if an unexpected commit occurs.
                with self.connection() as conn:
                    with conn.cursor() as cur:

                        cur.execute(
                            """
                            UPDATE pdf_uploads
                            SET page_id = NULL
                            WHERE id = %s AND page_id = %s
                            """,
                            (
                                fixture["pdf_id"],
                                new_page_id,
                            ),
                        )

                        cur.execute(
                            "DELETE FROM pages WHERE id = %s",
                            (new_page_id,),
                        )

                    conn.commit()

    def test_rollback_existing_article_update(self):
        """Rollback a new article revision and PDF binding."""

        import json

        with self.article_fixture() as fixture:

            page_id = fixture["page_id"]

            old_title = "Original article"
            old_content = {
                "html": "<p>Original content</p>",
            }

            with self.connection() as conn:
                with conn.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pages
                        SET title = %s,
                            current_version = 1
                        WHERE id = %s
                        """,
                        (old_title, page_id),
                    )

                    cur.execute(
                        """
                        INSERT INTO page_revisions (
                            page_id,
                            version,
                            title,
                            content,
                            editor_id
                        )
                        VALUES (%s, 1, %s, %s::jsonb, %s)
                        """,
                        (
                            page_id,
                            old_title,
                            json.dumps(old_content),
                            fixture["user_id"],
                        ),
                    )

                conn.commit()

            def article_state(conn):

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        SELECT title, current_version
                        FROM pages
                        WHERE id = %s
                        """,
                        (page_id,),
                    )

                    page = cur.fetchone()

                    cur.execute(
                        """
                        SELECT version, title, content
                        FROM page_revisions
                        WHERE page_id = %s
                        ORDER BY version
                        """,
                        (page_id,),
                    )

                    return page, cur.fetchall()

            with self.connection() as conn:

                before_article = article_state(conn)

                before_import = self.snapshot(
                    conn,
                    fixture,
                )

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pages
                        SET title = %s,
                            current_version = 2
                        WHERE id = %s
                        """,
                        ("Updated article", page_id),
                    )

                    cur.execute(
                        """
                        INSERT INTO page_revisions (
                            page_id,
                            version,
                            title,
                            content,
                            editor_id
                        )
                        VALUES (%s, 2, %s, %s::jsonb, %s)
                        """,
                        (
                            page_id,
                            "Updated article",
                            json.dumps({
                                "html": fixture["html"],
                            }),
                            fixture["user_id"],
                        ),
                    )

                result = self.bind(
                    conn,
                    fixture,
                )

                self.assertEqual(
                    result,
                    [fixture["import_id"]],
                )

                self.assert_saved(conn, fixture)

                current_page, revisions = article_state(conn)

                self.assertEqual(
                    current_page,
                    ("Updated article", 2),
                )

                self.assertEqual(
                    len(revisions),
                    2,
                )

                conn.rollback()

            with self.connection() as observer:

                self.assertEqual(
                    article_state(observer),
                    before_article,
                )

                self.assertEqual(
                    self.snapshot(observer, fixture),
                    before_import,
                )

                self.assert_ready(
                    observer,
                    fixture,
                )



    @contextmanager
    def ordinary_pdf_fixture(self, fixture):
        """Create an ordinary PDF without an import."""

        pdf_id = str(uuid4())

        with self.connection() as conn:
            with conn.cursor() as cur:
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
                        fixture["user_id"],
                        "ordinary-fixture.pdf",
                        pdf_id.replace("-", "") + ".pdf",
                        1024,
                        "c" * 64,
                    ),
                )

            conn.commit()

        try:
            yield pdf_id

        finally:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        DELETE FROM pdf_uploads
                        WHERE id = %s
                        """,
                        (pdf_id,),
                    )

                conn.commit()

    def ordinary_pdf_page(self, conn, pdf_id):
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT page_id::text
                FROM pdf_uploads
                WHERE id = %s
                """,
                (pdf_id,),
            )

            row = cur.fetchone()

        self.assertIsNotNone(row)

        return row[0]

    def mixed_pdf_html(self, fixture, ordinary_id):
        return (
            fixture["html"]
            + f'<div data-pdf-id="{ordinary_id}"></div>'
        )

    def test_e1_mixed_pdf_binding(self):
        with self.article_fixture() as fixture:
            with self.ordinary_pdf_fixture(
                fixture
            ) as ordinary_id:

                html = self.mixed_pdf_html(
                    fixture,
                    ordinary_id,
                )

                with self.connection() as conn:
                    result = self.bind(
                        conn,
                        fixture,
                        html=html,
                    )

                    self.assertEqual(
                        result,
                        [fixture["import_id"]],
                    )

                    conn.commit()

                with self.connection() as observer:
                    self.assert_saved(
                        observer,
                        fixture,
                    )

                    self.assertEqual(
                        self.ordinary_pdf_page(
                            observer,
                            ordinary_id,
                        ),
                        fixture["page_id"],
                    )

    def test_e2_mixed_pdf_reverse_order(self):
        from concurrent.futures import ThreadPoolExecutor

        with self.article_fixture() as fixture:
            with self.ordinary_pdf_fixture(
                fixture
            ) as ordinary_id:

                import_id = fixture["import_id"]

                pdf_ids = sorted([
                    fixture["pdf_id"],
                    ordinary_id,
                ])

                with self.connection() as blocker:
                    with self.connection() as waiter:
                        with self.connection() as observer:

                            observer.autocommit = True

                            binding.lock_import_materials(
                                blocker,
                                [import_id],
                                additional_pdf_ids=pdf_ids,
                            )

                            def acquire():
                                try:
                                    result = (
                                        binding.lock_import_materials(
                                            waiter,
                                            [import_id],
                                            additional_pdf_ids=list(
                                                reversed(pdf_ids)
                                            ),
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
                                    infrastructure.PDFImportConcurrencyPGTests.wait_for_blocker(
                                        self,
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
                                {import_id},
                            )

                            self.assertEqual(
                                result[import_id]["revision"],
                                3,
                            )

                            self.assert_ready(
                                observer,
                                fixture,
                            )

                            self.assertIsNone(
                                self.ordinary_pdf_page(
                                    observer,
                                    ordinary_id,
                                )
                            )

    def test_e3_mixed_pdf_rollback(self):
        with self.article_fixture() as fixture:
            with self.ordinary_pdf_fixture(
                fixture
            ) as ordinary_id:

                html = self.mixed_pdf_html(
                    fixture,
                    ordinary_id,
                )

                with self.connection() as conn:
                    before = self.snapshot(
                        conn,
                        fixture,
                    )

                    result = self.bind(
                        conn,
                        fixture,
                        html=html,
                    )

                    self.assertEqual(
                        result,
                        [fixture["import_id"]],
                    )

                    self.assert_saved(
                        conn,
                        fixture,
                    )

                    self.assertEqual(
                        self.ordinary_pdf_page(
                            conn,
                            ordinary_id,
                        ),
                        fixture["page_id"],
                    )

                    conn.rollback()

                with self.connection() as observer:
                    self.assertEqual(
                        self.snapshot(
                            observer,
                            fixture,
                        ),
                        before,
                    )

                    self.assertIsNone(
                        self.ordinary_pdf_page(
                            observer,
                            ordinary_id,
                        )
                    )



    @contextmanager
    def controlled_repository_transaction(
        self,
        conn,
        *,
        before_commit=None,
        allow_commit=None,
    ):
        """Run real repository SQL on a verified connection.

        The optional events allow a test to pause
        the transaction immediately before commit.
        The caller owns the connection lifecycle.
        """

        if (before_commit is None) != (allow_commit is None):
            raise ValueError(
                "Both commit control events are required"
            )

        try:
            yield conn

            if before_commit is not None:
                before_commit.set()

                if not allow_commit.wait(timeout=10):
                    raise TimeoutError(
                        "Repository commit was not released"
                    )

            conn.commit()

        except BaseException:
            conn.rollback()
            raise

    def observe_repository_blocker(
        self,
        observer,
        waiting_pid,
        blocking_pid,
        *,
        timeout=5.0,
    ):
        """Observe a real PostgreSQL blocking dependency."""

        infrastructure.PDFImportConcurrencyPGTests.wait_for_blocker(
            self,
            observer,
            waiting_pid,
            blocking_pid,
            timeout=timeout,
        )



    def test_f1_binding_wins_against_cancel(self):
        """A committed binding prevents concurrent cancellation."""

        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with self.article_fixture(
            with_image=True
        ) as fixture:

            with self.connection() as writer:
                with self.connection() as canceller:
                    with self.connection() as observer:

                        observer.autocommit = True

                        result = self.bind(
                            writer,
                            fixture,
                        )

                        self.assertEqual(
                            result,
                            [fixture["import_id"]],
                        )

                        self.assert_saved(
                            writer,
                            fixture,
                        )

                        self.assert_ready(
                            observer,
                            fixture,
                        )

                        saved_state = self.snapshot(
                            writer,
                            fixture,
                        )

                        def cancel():
                            return repository.cancel_import(
                                fixture["import_id"],
                                fixture["user"],
                                3,
                            )

                        with patch.object(
                            repository.db,
                            "transaction",
                            side_effect=lambda: (
                                self.controlled_repository_transaction(
                                    canceller
                                )
                            ),
                        ):

                            with ThreadPoolExecutor(
                                max_workers=1
                            ) as pool:

                                future = pool.submit(cancel)

                                try:
                                    self.observe_repository_blocker(
                                        observer,
                                        canceller.get_backend_pid(),
                                        writer.get_backend_pid(),
                                    )

                                    self.assertFalse(
                                        future.done()
                                    )

                                    writer.commit()

                                finally:
                                    writer.rollback()

                                outcome = future.result(
                                    timeout=12
                                )

                        self.assertEqual(
                            outcome,
                            "conflict",
                        )

                        self.assert_saved(
                            observer,
                            fixture,
                        )

                        self.assertEqual(
                            self.snapshot(
                                observer,
                                fixture,
                            ),
                            saved_state,
                        )

                        with observer.cursor() as cur:
                            cur.execute(
                                """
                                SELECT count(*)
                                FROM pdf_import_images
                                WHERE id = %s
                                  AND import_id = %s
                                """,
                                (
                                    fixture["image_id"],
                                    fixture["import_id"],
                                ),
                            )

                            self.assertEqual(
                                cur.fetchone()[0],
                                1,
                            )

    def test_f2_cancel_wins_against_binding(self):
        """A committed cancellation prevents stale binding."""

        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with self.article_fixture(
            with_image=True
        ) as fixture:

            with self.connection() as canceller:
                with self.connection() as writer:
                    with self.connection() as observer:

                        observer.autocommit = True

                        before_commit = Event()
                        allow_commit = Event()

                        def cancel():
                            return repository.cancel_import(
                                fixture["import_id"],
                                fixture["user"],
                                3,
                            )

                        def save():
                            with writer:
                                return self.bind(
                                    writer,
                                    fixture,
                                )

                        with patch.object(
                            repository.db,
                            "transaction",
                            side_effect=lambda: (
                                self.controlled_repository_transaction(
                                    canceller,
                                    before_commit=before_commit,
                                    allow_commit=allow_commit,
                                )
                            ),
                        ):

                            with ThreadPoolExecutor(
                                max_workers=2
                            ) as pool:

                                cancel_future = pool.submit(
                                    cancel
                                )

                                try:
                                    self.assertTrue(
                                        before_commit.wait(
                                            timeout=5
                                        ),
                                        "Cancellation did not reach commit",
                                    )

                                    self.assertFalse(
                                        cancel_future.done()
                                    )

                                    self.assert_ready(
                                        observer,
                                        fixture,
                                    )

                                    save_future = pool.submit(
                                        save
                                    )

                                    self.observe_repository_blocker(
                                        observer,
                                        writer.get_backend_pid(),
                                        canceller.get_backend_pid(),
                                    )

                                    self.assertFalse(
                                        save_future.done()
                                    )

                                finally:
                                    allow_commit.set()

                                self.assertEqual(
                                    cancel_future.result(
                                        timeout=12
                                    ),
                                    "cancelled",
                                )

                                with self.assertRaisesRegex(
                                    binding.ImportRevisionConflict,
                                    "^Import is not ready$",
                                ):
                                    save_future.result(
                                        timeout=12
                                    )

                                self.assertEqual(writer.get_transaction_status(), TRANSACTION_STATUS_IDLE)

                        state = self.snapshot(
                            observer,
                            fixture,
                        )

                        self.assertEqual(
                            state[:3],
                            ("cancelled", 4, None),
                        )

                        self.assertIsNone(
                            state[3]
                        )

                        self.assertEqual(
                            state[7],
                            [],
                        )

                        self.assertEqual(
                            state[8],
                            [],
                        )

                        with observer.cursor() as cur:
                            cur.execute(
                                """
                                SELECT count(*)
                                FROM pdf_import_images
                                WHERE id = %s
                                  AND import_id = %s
                                """,
                                (
                                    fixture["image_id"],
                                    fixture["import_id"],
                                ),
                            )

                            self.assertEqual(
                                cur.fetchone()[0],
                                1,
                            )



    def prepare_review_fixture(self, fixture):
        """Prepare an eligible scan with valid protected HTML."""

        from psycopg2.extras import Json
        from app.content import clean
        from app.pdf_links import extract_pdf_ids
        from app.pdf_image_references import extract_pdf_image_ids
        from app.pdf_import_scan_review import exclude_scan_images

        image_id = fixture["image_id"]
        pdf_id = fixture["pdf_id"]

        self.assertIsNotNone(image_id)

        html = clean(
            '<p>Recognized scan text</p>'
            f'<img src="/api/pdf-images/{image_id}" '
            'alt="Изображение 1 из исходного PDF, страница 1">'
            f'<div data-pdf-id="{pdf_id}"></div>'
        )

        candidates = [
            {
                "page_number": 1,
                "eligible": True,
            }
        ]

        self.assertEqual(
            clean(html),
            html,
        )

        self.assertEqual(
            extract_pdf_ids(html),
            {pdf_id},
        )

        self.assertEqual(
            extract_pdf_image_ids(html),
            {image_id},
        )

        reviewed_html = exclude_scan_images(
            html,
            candidates,
            [1],
            1,
        )

        self.assertEqual(
            clean(reviewed_html),
            reviewed_html,
        )

        self.assertEqual(
            extract_pdf_ids(reviewed_html),
            {pdf_id},
        )

        self.assertEqual(
            extract_pdf_image_ids(reviewed_html),
            set(),
        )

        self.assertIn(
            "Recognized scan text",
            reviewed_html,
        )

        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE pdf_imports
                    SET preview_html = %s,
                        scan_candidates = %s,
                        excluded_scan_pages = '[]'::jsonb
                    WHERE id = %s
                      AND status = 'ready'
                      AND revision = 3
                    """,
                    (
                        html,
                        Json(candidates),
                        fixture["import_id"],
                    ),
                )

                self.assertEqual(
                    cur.rowcount,
                    1,
                )

            conn.commit()

        fixture["html"] = html

        return reviewed_html

    def test_f3_binding_wins_against_review(self):
        """A saved import cannot be reviewed concurrently."""

        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with self.article_fixture(
            with_image=True
        ) as fixture:

            self.prepare_review_fixture(fixture)

            with self.connection() as writer:
                with self.connection() as reviewer:
                    with self.connection() as observer:

                        observer.autocommit = True

                        before = self.snapshot(
                            observer,
                            fixture,
                        )

                        self.assertEqual(
                            self.bind(writer, fixture),
                            [fixture["import_id"]],
                        )

                        self.assert_saved(
                            writer,
                            fixture,
                        )

                        saved_state = self.snapshot(
                            writer,
                            fixture,
                        )

                        self.assertEqual(
                            self.snapshot(observer, fixture),
                            before,
                        )

                        def review():
                            return repository.review_import(
                                fixture["import_id"],
                                fixture["user"],
                                3,
                                [1],
                            )

                        with patch.object(
                            repository.db,
                            "transaction",
                            side_effect=lambda: (
                                self.controlled_repository_transaction(
                                    reviewer
                                )
                            ),
                        ):

                            with ThreadPoolExecutor(
                                max_workers=1
                            ) as pool:

                                future = pool.submit(review)

                                try:
                                    self.observe_repository_blocker(
                                        observer,
                                        reviewer.get_backend_pid(),
                                        writer.get_backend_pid(),
                                    )

                                    self.assertFalse(
                                        future.done()
                                    )

                                    writer.commit()

                                finally:
                                    writer.rollback()

                                outcome = future.result(
                                    timeout=12
                                )

                        self.assertEqual(
                            outcome,
                            "conflict",
                        )

                        self.assert_saved(
                            observer,
                            fixture,
                        )

                        self.assertEqual(
                            self.snapshot(observer, fixture),
                            saved_state,
                        )

                        self.assertEqual(
                            saved_state[3:],
                            before[3:],
                        )

    def test_f4_review_wins_against_binding(self):
        """A reviewed import rejects stale HTML and revisions."""

        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        from app import pdf_import_repository as repository
        from app.pdf_image_references import extract_pdf_image_ids

        with self.article_fixture(
            with_image=True
        ) as fixture:

            reviewed_html = self.prepare_review_fixture(
                fixture
            )

            with self.connection() as reviewer:
                with self.connection() as writer:
                    with self.connection() as observer:

                        observer.autocommit = True

                        before = self.snapshot(
                            observer,
                            fixture,
                        )

                        before_commit = Event()
                        allow_commit = Event()

                        def review():
                            return repository.review_import(
                                fixture["import_id"],
                                fixture["user"],
                                3,
                                [1],
                            )

                        def save_stale():
                            with writer:
                                return self.bind(
                                    writer,
                                    fixture,
                                )

                        with patch.object(
                            repository.db,
                            "transaction",
                            side_effect=lambda: (
                                self.controlled_repository_transaction(
                                    reviewer,
                                    before_commit=before_commit,
                                    allow_commit=allow_commit,
                                )
                            ),
                        ):

                            with ThreadPoolExecutor(
                                max_workers=2
                            ) as pool:

                                review_future = pool.submit(
                                    review
                                )

                                try:
                                    self.assertTrue(
                                        before_commit.wait(
                                            timeout=5
                                        ),
                                        "Review did not reach commit",
                                    )

                                    self.assertFalse(
                                        review_future.done()
                                    )

                                    self.assertEqual(
                                        self.snapshot(
                                            observer,
                                            fixture,
                                        ),
                                        before,
                                    )

                                    save_future = pool.submit(
                                        save_stale
                                    )

                                    self.observe_repository_blocker(
                                        observer,
                                        writer.get_backend_pid(),
                                        reviewer.get_backend_pid(),
                                    )

                                    self.assertFalse(
                                        save_future.done()
                                    )

                                finally:
                                    allow_commit.set()

                                self.assertEqual(
                                    review_future.result(
                                        timeout=12
                                    ),
                                    "ready",
                                )

                                with self.assertRaisesRegex(
                                    binding.ImportRevisionConflict,
                                    "^Import revision conflict$",
                                ):
                                    save_future.result(
                                        timeout=12
                                    )

                                self.assertEqual(writer.get_transaction_status(), TRANSACTION_STATUS_IDLE)

                        state = self.snapshot(
                            observer,
                            fixture,
                        )

                        self.assertEqual(
                            state[:3],
                            ("ready", 4, None),
                        )

                        self.assertEqual(
                            state[3],
                            reviewed_html,
                        )

                        self.assertEqual(
                            state[4:6],
                            before[4:6],
                        )

                        self.assertEqual(
                            state[7],
                            [],
                        )

                        self.assertEqual(
                            state[8],
                            [1],
                        )

                        self.assertEqual(
                            extract_pdf_image_ids(state[3]),
                            set(),
                        )

                        self.assertTrue(
                            any(
                                "исключены" in warning
                                for warning in state[6]
                            )
                        )

                        # Correct HTML but stale revision must fail.
                        with self.assertRaises(
                            binding.ImportRevisionConflict
                        ):
                            try:
                                self.bind(
                                    writer,
                                    fixture,
                                    html=reviewed_html,
                                    revisions={
                                        fixture["import_id"]: 3,
                                    },
                                )

                            finally:
                                writer.rollback()

                        self.assertEqual(
                            self.snapshot(observer, fixture),
                            state,
                        )

                        # Retry with the current preview and revision.
                        result = self.bind(
                            writer,
                            fixture,
                            html=reviewed_html,
                            revisions={
                                fixture["import_id"]: 4,
                            },
                        )

                        self.assertEqual(
                            result,
                            [fixture["import_id"]],
                        )

                        writer.commit()

                        final_state = self.snapshot(
                            observer,
                            fixture,
                        )

                        self.assertEqual(
                            final_state[:3],
                            (
                                "saved",
                                5,
                                fixture["page_id"],
                            ),
                        )

                        self.assertEqual(
                            final_state[3:],
                            state[3:],
                        )

                        # Exclusion removes the image from HTML,
                        # not its registered database metadata.
                        with observer.cursor() as cur:
                            cur.execute(
                                """
                                SELECT count(*)
                                FROM pdf_import_images
                                WHERE id = %s
                                  AND import_id = %s
                                """,
                                (
                                    fixture["image_id"],
                                    fixture["import_id"],
                                ),
                            )

                            self.assertEqual(
                                cur.fetchone()[0],
                                1,
                            )



    def prepare_processing_fixture(
        self,
        fixture,
        *,
        lease_seconds=60,
    ):
        """Prepare a processing import with a real worker lease."""

        from types import SimpleNamespace

        worker_token = str(uuid4())

        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE pdf_imports
                    SET status = 'processing',
                        worker_token = %s,
                        lease_expires_at = clock_timestamp()
                            + (%s * interval '1 second'),
                        started_at = clock_timestamp(),
                        finished_at = NULL,
                        updated_at = clock_timestamp(),
                        preview_html = NULL,
                        title = NULL,
                        page_count = NULL,
                        warnings = '[]'::jsonb,
                        scan_candidates = '[]'::jsonb,
                        excluded_scan_pages = '[]'::jsonb,
                        error_code = NULL
                    WHERE id = %s
                      AND status = 'ready'
                      AND revision = 3
                    """,
                    (
                        worker_token,
                        lease_seconds,
                        fixture["import_id"],
                    ),
                )

                self.assertEqual(cur.rowcount, 1)

            conn.commit()

        article = SimpleNamespace(
            pdf_id=fixture["pdf_id"],
            title="Completed worker article",
            html=fixture["html"],
            page_count=1,
            warnings=["Worker completion fixture"],
            scan_candidates=[],
            images=[],
        )

        return worker_token, article

    def worker_lease_snapshot(self, conn, fixture):
        """Read worker ownership and lease metadata."""

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    worker_token::text,
                    lease_expires_at,
                    started_at,
                    finished_at,
                    error_code
                FROM pdf_imports
                WHERE id = %s
                """,
                (fixture["import_id"],),
            )

            row = cur.fetchone()

        self.assertIsNotNone(row)

        return row

    def test_f5_completion_after_pdf_lock(self):
        """A valid worker completes after waiting for the PDF."""

        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with self.article_fixture() as fixture:

            worker_token, article = (
                self.prepare_processing_fixture(
                    fixture,
                    lease_seconds=60,
                )
            )

            with self.connection() as blocker,                     self.connection() as worker,                     self.connection() as observer:

                observer.autocommit = True

                before = self.snapshot(observer, fixture)

                self.assertEqual(
                    before[:3],
                    ("processing", 3, None),
                )

                with blocker.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id
                        FROM pdf_uploads
                        WHERE id = %s
                        FOR UPDATE
                        """,
                        (fixture["pdf_id"],),
                    )

                    self.assertIsNotNone(cur.fetchone())

                def complete():
                    return repository.complete_import(
                        fixture["import_id"],
                        worker_token,
                        article,
                    )

                with patch.object(
                    repository.db,
                    "transaction",
                    side_effect=lambda: (
                        self.controlled_repository_transaction(
                            worker
                        )
                    ),
                ):
                    with ThreadPoolExecutor(
                        max_workers=1
                    ) as pool:

                        future = pool.submit(complete)

                        try:
                            self.observe_repository_blocker(
                                observer,
                                worker.get_backend_pid(),
                                blocker.get_backend_pid(),
                            )

                            self.assertFalse(future.done())

                            self.assertEqual(
                                self.snapshot(observer, fixture),
                                before,
                            )

                            blocker.commit()

                        finally:
                            blocker.rollback()

                        outcome = future.result(timeout=12)

                self.assertIs(outcome, True)

                state = self.snapshot(observer, fixture)

                self.assertEqual(
                    state[:3],
                    ("ready", 4, None),
                )

                self.assertEqual(state[3], article.html)
                self.assertEqual(state[4], article.title)
                self.assertEqual(state[5], article.page_count)
                self.assertEqual(state[6], article.warnings)
                self.assertEqual(state[7], [])
                self.assertEqual(state[8], [])

                lease = self.worker_lease_snapshot(
                    observer,
                    fixture,
                )

                self.assertIsNone(lease[0])
                self.assertIsNone(lease[1])
                self.assertIsNotNone(lease[2])
                self.assertIsNotNone(lease[3])
                self.assertIsNone(lease[4])

    def test_f6_lease_expires_during_pdf_lock(self):
        """An expired worker cannot publish after a lock wait."""

        import time
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with self.article_fixture() as fixture:

            worker_token, article = (
                self.prepare_processing_fixture(
                    fixture,
                    lease_seconds=60,
                )
            )

            with self.connection() as blocker,                     self.connection() as worker,                     self.connection() as observer:

                observer.autocommit = True

                with worker.cursor() as cur:
                    cur.execute("SET lock_timeout = '20s'")
                    cur.execute("SET statement_timeout = '25s'")

                worker.commit()

                with blocker.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE pdf_imports
                        SET lease_expires_at =
                            clock_timestamp()
                            + interval '6 seconds'
                        WHERE id = %s
                          AND worker_token = %s
                        """,
                        (
                            fixture["import_id"],
                            worker_token,
                        ),
                    )

                    self.assertEqual(cur.rowcount, 1)

                blocker.commit()

                before = self.snapshot(observer, fixture)

                before_lease = self.worker_lease_snapshot(
                    observer,
                    fixture,
                )

                self.assertEqual(
                    before[:3],
                    ("processing", 3, None),
                )

                self.assertEqual(
                    before_lease[0],
                    worker_token,
                )

                with blocker.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id
                        FROM pdf_uploads
                        WHERE id = %s
                        FOR UPDATE
                        """,
                        (fixture["pdf_id"],),
                    )

                    self.assertIsNotNone(cur.fetchone())

                def complete():
                    return repository.complete_import(
                        fixture["import_id"],
                        worker_token,
                        article,
                    )

                with patch.object(
                    repository.db,
                    "transaction",
                    side_effect=lambda: (
                        self.controlled_repository_transaction(
                            worker
                        )
                    ),
                ):
                    with ThreadPoolExecutor(
                        max_workers=1
                    ) as pool:

                        future = pool.submit(complete)

                        try:
                            self.observe_repository_blocker(
                                observer,
                                worker.get_backend_pid(),
                                blocker.get_backend_pid(),
                            )

                            self.assertFalse(future.done())

                            with observer.cursor() as cur:
                                cur.execute(
                                    """
                                    SELECT lease_expires_at
                                        > clock_timestamp()
                                    FROM pdf_imports
                                    WHERE id = %s
                                    """,
                                    (fixture["import_id"],),
                                )

                                self.assertTrue(
                                    cur.fetchone()[0],
                                    "Lease expired before observed wait",
                                )

                            deadline = time.monotonic() + 10
                            expired = False

                            while time.monotonic() < deadline:

                                with observer.cursor() as cur:
                                    cur.execute(
                                        """
                                        SELECT lease_expires_at
                                            <= clock_timestamp()
                                        FROM pdf_imports
                                        WHERE id = %s
                                        """,
                                        (fixture["import_id"],),
                                    )

                                    expired = cur.fetchone()[0]

                                if expired:
                                    break

                                time.sleep(0.05)

                            self.assertTrue(
                                expired,
                                "Worker lease did not expire",
                            )

                            self.assertFalse(future.done())

                            self.observe_repository_blocker(
                                observer,
                                worker.get_backend_pid(),
                                blocker.get_backend_pid(),
                            )

                            blocker.commit()

                        finally:
                            blocker.rollback()

                        with self.assertRaises(
                            repository.ImportLeaseLostError
                        ):
                            future.result(timeout=12)

                self.assertEqual(
                    self.snapshot(observer, fixture),
                    before,
                )

                self.assertEqual(
                    self.worker_lease_snapshot(
                        observer,
                        fixture,
                    ),
                    before_lease,
                )

                with observer.cursor() as cur:
                    cur.execute(
                        """
                        SELECT count(*)
                        FROM pdf_import_images
                        WHERE import_id = %s
                        """,
                        (fixture["import_id"],),
                    )

                    self.assertEqual(cur.fetchone()[0], 0)



    def prepare_expiration_fixture(
        self,
        fixture,
        *,
        status="ready",
        expires_in=3600,
        lease_in=None,
        revision=3,
    ):
        """Prepare committed expiration data using database time."""

        from uuid import uuid4

        allowed_statuses = {
            "queued",
            "processing",
            "ready",
            "failed",
            "cancelled",
            "expired",
        }

        if status not in allowed_statuses:
            raise ValueError("Unsupported fixture status")

        if type(expires_in) is not int:
            raise ValueError("Invalid expiration offset")

        if not -86400 <= expires_in <= 86400:
            raise ValueError("Expiration offset out of range")

        if type(revision) is not int:
            raise ValueError("Invalid fixture revision")

        if not 0 <= revision <= 2147483647:
            raise ValueError("Fixture revision out of range")

        if status == "processing":

            if type(lease_in) is not int:
                raise ValueError("Processing lease required")

            if not -86400 <= lease_in <= 86400:
                raise ValueError("Lease offset out of range")

            worker_token = str(uuid4())

        else:

            if lease_in is not None:
                raise ValueError("Unexpected worker lease")

            worker_token = None

        with self.connection() as conn:

            with conn.cursor() as cur:

                cur.execute(
                    """
                    UPDATE pdf_imports
                    SET status = %s,
                        revision = %s,
                        created_at = clock_timestamp()
                            - interval '2 days',
                        expires_at = clock_timestamp()
                            + (%s * interval '1 second'),
                        updated_at = clock_timestamp(),
                        worker_token = %s::uuid,
                        lease_expires_at = CASE
                            WHEN %s = 'processing'
                            THEN clock_timestamp()
                                + (%s * interval '1 second')
                            ELSE NULL
                        END,
                        started_at = CASE
                            WHEN %s = 'processing'
                            THEN clock_timestamp()
                            ELSE NULL
                        END,
                        finished_at = CASE
                            WHEN %s IN ('queued', 'processing')
                            THEN NULL
                            ELSE clock_timestamp()
                        END,
                        title = CASE
                            WHEN %s = 'ready'
                            THEN title
                            ELSE NULL
                        END,
                        preview_html = CASE
                            WHEN %s = 'ready'
                            THEN preview_html
                            ELSE NULL
                        END,
                        page_count = CASE
                            WHEN %s = 'ready'
                            THEN page_count
                            ELSE NULL
                        END,
                        warnings = '[]'::jsonb,
                        scan_candidates = '[]'::jsonb,
                        excluded_scan_pages = '[]'::jsonb,
                        error_code = NULL
                    WHERE id = %s
                      AND status = 'ready'
                    """,
                    (
                        status,
                        revision,
                        expires_in,
                        worker_token,
                        status,
                        lease_in,
                        status,
                        status,
                        status,
                        status,
                        status,
                        fixture["import_id"],
                    ),
                )

                self.assertEqual(cur.rowcount, 1)

            conn.commit()

        return worker_token

    def expiration_snapshot(self, conn, fixture):
        """Read complete import and attachment metadata."""

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    to_jsonb(i),
                    to_jsonb(p),
                    COALESCE(
                        (
                            SELECT jsonb_agg(
                                to_jsonb(img)
                                ORDER BY img.id
                            )
                            FROM pdf_import_images AS img
                            WHERE img.import_id = i.id
                        ),
                        '[]'::jsonb
                    )
                FROM pdf_imports AS i
                JOIN pdf_uploads AS p
                    ON p.id = i.pdf_id
                WHERE i.id = %s
                """,
                (fixture["import_id"],),
            )

            row = cur.fetchone()

        self.assertIsNotNone(row)

        return {
            "import": row[0],
            "pdf": row[1],
            "images": row[2],
        }

    def run_expiration(self, conn=None):
        """Execute real repository expiration SQL."""

        from app import pdf_import_repository as repository

        if conn is not None:
            return repository.expire_stale_imports(
                conn=conn,
            )

        with self.connection() as own:

            result = repository.expire_stale_imports(
                conn=own,
            )

            own.commit()

            return result



    def assert_expiration_transition(
        self,
        before,
        after,
        *,
        expected_status,
    ):
        """Verify expiration changes only permitted metadata."""

        old = before["import"]
        new = after["import"]

        self.assertEqual(
            new["status"],
            expected_status,
        )

        self.assertEqual(
            new["revision"],
            old["revision"] + 1,
        )

        self.assertIsNone(new["worker_token"])
        self.assertIsNone(new["lease_expires_at"])
        self.assertIsNotNone(new["finished_at"])

        self.assertEqual(
            before["pdf"],
            after["pdf"],
        )

        self.assertEqual(
            before["images"],
            after["images"],
        )

        allowed_changes = {
            "status",
            "revision",
            "worker_token",
            "lease_expires_at",
            "finished_at",
            "updated_at",
        }

        if expected_status == "expired":

            allowed_changes.update({
                "preview_html",
                "scan_candidates",
            })

            self.assertIsNone(
                new["preview_html"]
            )

            self.assertEqual(
                new["scan_candidates"],
                [],
            )

            if old["finished_at"] is not None:
                self.assertEqual(
                    new["finished_at"],
                    old["finished_at"],
                )

        elif expected_status == "failed":

            allowed_changes.add("error_code")

            self.assertEqual(
                new["error_code"],
                "processing_timeout",
            )

        else:

            self.fail(
                "Unexpected expiration transition"
            )

        self.assertEqual(
            {
                key: value
                for key, value in old.items()
                if key not in allowed_changes
            },
            {
                key: value
                for key, value in new.items()
                if key not in allowed_changes
            },
        )

    def test_g1_total_expiration(self):
        """Every eligible expired import becomes expired."""

        from contextlib import ExitStack

        statuses = (
            "queued",
            "processing",
            "ready",
            "failed",
            "cancelled",
        )

        with ExitStack() as stack:

            fixtures = {}

            for status in statuses:

                fixture = stack.enter_context(
                    self.article_fixture(
                        with_image=(status == "ready"),
                    )
                )

                self.prepare_expiration_fixture(
                    fixture,
                    status=status,
                    expires_in=-60,
                    lease_in=(
                        -30
                        if status == "processing"
                        else None
                    ),
                )

                fixtures[status] = fixture

            # Keep scan metadata in the ready fixture to
            # verify that expiration clears it.
            with self.connection() as conn:

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pdf_imports
                        SET scan_candidates =
                            '[{"page_number": 1,
                               "eligible": true}]'::jsonb
                        WHERE id = %s
                        """,
                        (
                            fixtures["ready"]["import_id"],
                        ),
                    )

                    self.assertEqual(cur.rowcount, 1)

                conn.commit()

            with self.connection() as observer:

                observer.autocommit = True

                before = {
                    status: self.expiration_snapshot(
                        observer,
                        fixture,
                    )
                    for status, fixture in fixtures.items()
                }

                result = self.run_expiration()

                self.assertEqual(
                    result,
                    {
                        "expired": 5,
                        "timed_out": 0,
                    },
                )

                after = {}

                for status, fixture in fixtures.items():

                    with self.subTest(status=status):

                        state = self.expiration_snapshot(
                            observer,
                            fixture,
                        )

                        self.assert_expiration_transition(
                            before[status],
                            state,
                            expected_status="expired",
                        )

                        after[status] = state

                # The ready import had a registered image.
                self.assertEqual(
                    len(after["ready"]["images"]),
                    1,
                )

                # Expiration must be idempotent.
                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 0,
                        "timed_out": 0,
                    },
                )

                for status, fixture in fixtures.items():

                    self.assertEqual(
                        self.expiration_snapshot(
                            observer,
                            fixture,
                        ),
                        after[status],
                    )

    def test_g2_worker_lease_timeout(self):
        """An expired lease fails an otherwise active import."""

        from app import pdf_import_repository as repository

        with self.article_fixture() as fixture:

            worker_token = (
                self.prepare_expiration_fixture(
                    fixture,
                    status="processing",
                    expires_in=3600,
                    lease_in=-60,
                )
            )

            self.assertIsNotNone(worker_token)

            with self.connection() as observer:

                observer.autocommit = True

                before = self.expiration_snapshot(
                    observer,
                    fixture,
                )

                self.assertFalse(
                    repository.has_valid_lease(
                        fixture["import_id"],
                        worker_token,
                        conn=observer,
                    )
                )

                result = self.run_expiration()

                self.assertEqual(
                    result,
                    {
                        "expired": 0,
                        "timed_out": 1,
                    },
                )

                after = self.expiration_snapshot(
                    observer,
                    fixture,
                )

                self.assert_expiration_transition(
                    before,
                    after,
                    expected_status="failed",
                )

                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 0,
                        "timed_out": 0,
                    },
                )

                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        fixture,
                    ),
                    after,
                )

    def test_g3_active_imports_preserved(self):
        """Expiration does not modify active imports."""

        from contextlib import ExitStack
        from app import pdf_import_repository as repository

        statuses = (
            "queued",
            "processing",
            "ready",
            "failed",
            "cancelled",
        )

        with ExitStack() as stack:

            fixtures = {}
            worker_token = None

            for status in statuses:

                fixture = stack.enter_context(
                    self.article_fixture(
                        with_image=(status == "ready"),
                    )
                )

                token = self.prepare_expiration_fixture(
                    fixture,
                    status=status,
                    expires_in=3600,
                    lease_in=(
                        1800
                        if status == "processing"
                        else None
                    ),
                )

                fixtures[status] = fixture

                if status == "processing":
                    worker_token = token

            with self.connection() as observer:

                observer.autocommit = True

                before = {
                    status: self.expiration_snapshot(
                        observer,
                        fixture,
                    )
                    for status, fixture in fixtures.items()
                }

                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 0,
                        "timed_out": 0,
                    },
                )

                for status, fixture in fixtures.items():

                    with self.subTest(status=status):

                        self.assertEqual(
                            self.expiration_snapshot(
                                observer,
                                fixture,
                            ),
                            before[status],
                        )

                self.assertTrue(
                    repository.has_valid_lease(
                        fixtures["processing"]["import_id"],
                        worker_token,
                        conn=observer,
                    )
                )

    def test_g4_terminal_imports_preserved(self):
        """Saved and previously expired imports remain intact."""

        from contextlib import ExitStack

        with ExitStack() as stack:

            saved = stack.enter_context(
                self.article_fixture(
                    with_image=True,
                )
            )

            expired = stack.enter_context(
                self.article_fixture()
            )

            # Create saved status through real binding.
            with self.connection() as writer:

                self.assertEqual(
                    self.bind(writer, saved),
                    [saved["import_id"]],
                )

                writer.commit()

            # Move only the lifetime of the saved import
            # into the past, preserving its saved status.
            with self.connection() as conn:

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pdf_imports
                        SET created_at =
                            clock_timestamp()
                            - interval '2 days',
                            expires_at =
                            clock_timestamp()
                            - interval '1 hour'
                        WHERE id = %s
                          AND status = 'saved'
                        """,
                        (saved["import_id"],),
                    )

                    self.assertEqual(cur.rowcount, 1)

                conn.commit()

            self.prepare_expiration_fixture(
                expired,
                status="ready",
                expires_in=-60,
            )

            # Produce the expired state using real
            # repository expiration.
            self.assertEqual(
                self.run_expiration(),
                {
                    "expired": 1,
                    "timed_out": 0,
                },
            )

            with self.connection() as observer:

                observer.autocommit = True

                saved_before = self.expiration_snapshot(
                    observer,
                    saved,
                )

                expired_before = self.expiration_snapshot(
                    observer,
                    expired,
                )

                self.assertEqual(
                    saved_before["import"]["status"],
                    "saved",
                )

                self.assertEqual(
                    saved_before["import"]["revision"],
                    4,
                )

                self.assertEqual(
                    saved_before["pdf"]["page_id"],
                    saved["page_id"],
                )

                self.assertEqual(
                    len(saved_before["images"]),
                    1,
                )

                self.assertEqual(
                    expired_before["import"]["status"],
                    "expired",
                )

                self.assertEqual(
                    expired_before["import"]["revision"],
                    4,
                )

                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 0,
                        "timed_out": 0,
                    },
                )

                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        saved,
                    ),
                    saved_before,
                )

                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        expired,
                    ),
                    expired_before,
                )



    def test_g5_expiration_wins_against_binding(self):
        """An expired import cannot be bound after a lock wait."""

        from concurrent.futures import ThreadPoolExecutor

        with self.article_fixture(
            with_image=True,
        ) as fixture:

            self.prepare_expiration_fixture(
                fixture,
                status="ready",
                expires_in=-60,
            )

            with (
                self.connection() as expirer,
                self.connection() as writer,
                self.connection() as observer,
            ):

                observer.autocommit = True

                before = self.expiration_snapshot(
                    observer,
                    fixture,
                )

                self.assertEqual(
                    before["import"]["status"],
                    "ready",
                )

                self.assertEqual(
                    before["import"]["revision"],
                    3,
                )

                self.assertEqual(
                    self.run_expiration(expirer),
                    {
                        "expired": 1,
                        "timed_out": 0,
                    },
                )

                expired_state = self.expiration_snapshot(
                    expirer,
                    fixture,
                )

                self.assert_expiration_transition(
                    before,
                    expired_state,
                    expected_status="expired",
                )

                # Uncommitted expiration is not visible
                # from an independent connection.
                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        fixture,
                    ),
                    before,
                )

                def save():
                    with writer:
                        return self.bind(
                            writer,
                            fixture,
                        )

                with ThreadPoolExecutor(
                    max_workers=1,
                ) as pool:

                    future = pool.submit(save)

                    try:

                        self.observe_repository_blocker(
                            observer,
                            writer.get_backend_pid(),
                            expirer.get_backend_pid(),
                        )

                        self.assertFalse(future.done())

                        self.assertEqual(
                            self.expiration_snapshot(
                                observer,
                                fixture,
                            ),
                            before,
                        )

                        expirer.commit()

                    finally:

                        expirer.rollback()

                    with self.assertRaisesRegex(
                        binding.ImportRevisionConflict,
                        "^Import has expired$",
                    ):
                        future.result(timeout=12)

                    self.assertEqual(writer.get_transaction_status(), TRANSACTION_STATUS_IDLE)

                final_state = self.expiration_snapshot(
                    observer,
                    fixture,
                )

                self.assertEqual(
                    final_state,
                    expired_state,
                )

                self.assertEqual(
                    final_state["import"]["status"],
                    "expired",
                )

                self.assertEqual(
                    final_state["import"]["revision"],
                    4,
                )

                self.assertIsNone(
                    final_state["pdf"]["page_id"]
                )

                self.assertEqual(
                    len(final_state["images"]),
                    1,
                )

    def test_g6_timeout_wins_against_completion(self):
        """A timed-out worker cannot publish after expiration."""

        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with self.article_fixture() as fixture:

            worker_token, article = (
                self.prepare_processing_fixture(
                    fixture,
                    lease_seconds=60,
                )
            )

            # Keep the overall import lifetime valid
            # but make the worker lease expire.
            with self.connection() as setup:

                with setup.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pdf_imports
                        SET lease_expires_at =
                            clock_timestamp()
                            - interval '60 seconds'
                        WHERE id = %s
                          AND worker_token = %s
                          AND status = 'processing'
                          AND expires_at > clock_timestamp()
                        """,
                        (
                            fixture["import_id"],
                            worker_token,
                        ),
                    )

                    self.assertEqual(cur.rowcount, 1)

                setup.commit()

            with (
                self.connection() as expirer,
                self.connection() as worker,
                self.connection() as observer,
            ):

                observer.autocommit = True

                before = self.expiration_snapshot(
                    observer,
                    fixture,
                )

                self.assertEqual(
                    before["import"]["status"],
                    "processing",
                )

                self.assertEqual(
                    before["import"]["revision"],
                    3,
                )

                self.assertFalse(
                    repository.has_valid_lease(
                        fixture["import_id"],
                        worker_token,
                        conn=observer,
                    )
                )

                self.assertEqual(
                    self.run_expiration(expirer),
                    {
                        "expired": 0,
                        "timed_out": 1,
                    },
                )

                failed_state = self.expiration_snapshot(
                    expirer,
                    fixture,
                )

                self.assert_expiration_transition(
                    before,
                    failed_state,
                    expected_status="failed",
                )

                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        fixture,
                    ),
                    before,
                )

                def complete():

                    return repository.complete_import(
                        fixture["import_id"],
                        worker_token,
                        article,
                    )

                with patch.object(
                    repository.db,
                    "transaction",
                    side_effect=lambda: (
                        self.controlled_repository_transaction(
                            worker
                        )
                    ),
                ):

                    with ThreadPoolExecutor(
                        max_workers=1,
                    ) as pool:

                        future = pool.submit(complete)

                        try:

                            self.observe_repository_blocker(
                                observer,
                                worker.get_backend_pid(),
                                expirer.get_backend_pid(),
                            )

                            self.assertFalse(future.done())

                            self.assertEqual(
                                self.expiration_snapshot(
                                    observer,
                                    fixture,
                                ),
                                before,
                            )

                            expirer.commit()

                        finally:

                            expirer.rollback()

                        with self.assertRaises(
                            repository.ImportLeaseLostError,
                        ):
                            future.result(timeout=12)

                final_state = self.expiration_snapshot(
                    observer,
                    fixture,
                )

                self.assertEqual(
                    final_state,
                    failed_state,
                )

                self.assertEqual(
                    final_state["import"]["status"],
                    "failed",
                )

                self.assertEqual(
                    final_state["import"]["revision"],
                    4,
                )

                self.assertEqual(
                    final_state["import"]["error_code"],
                    "processing_timeout",
                )

                self.assertIsNone(
                    final_state["import"]["preview_html"]
                )

                self.assertIsNone(
                    final_state["pdf"]["page_id"]
                )

                self.assertEqual(
                    final_state["images"],
                    [],
                )



    def test_g7_expiration_lock_order(self):
        """Expiration locks multiple imports in UUID order."""

        from contextlib import ExitStack
        from concurrent.futures import ThreadPoolExecutor

        with ExitStack() as stack:

            fixtures = [
                stack.enter_context(
                    self.article_fixture()
                )
                for _ in range(2)
            ]

            for fixture in fixtures:

                self.prepare_expiration_fixture(
                    fixture,
                    status="ready",
                    expires_in=-60,
                )

            ordered = sorted(
                fixtures,
                key=lambda item: item["import_id"],
            )

            first, second = ordered

            with (
                self.connection() as blocker,
                self.connection() as expirer,
                self.connection() as observer,
                self.connection() as probe,
            ):

                observer.autocommit = True

                before = {
                    item["import_id"]:
                        self.expiration_snapshot(
                            observer,
                            item,
                        )
                    for item in ordered
                }

                with blocker.cursor() as cur:

                    cur.execute(
                        """
                        SELECT id
                        FROM pdf_imports
                        WHERE id = %s
                        FOR UPDATE
                        """,
                        (first["import_id"],),
                    )

                    self.assertIsNotNone(
                        cur.fetchone()
                    )

                def expire():

                    try:

                        result = self.run_expiration(
                            expirer
                        )

                        expirer.commit()

                        return result

                    except BaseException:

                        expirer.rollback()
                        raise

                with ThreadPoolExecutor(
                    max_workers=1,
                ) as pool:

                    future = pool.submit(expire)

                    try:

                        self.observe_repository_blocker(
                            observer,
                            expirer.get_backend_pid(),
                            blocker.get_backend_pid(),
                        )

                        self.assertFalse(future.done())

                        # The second row must not be
                        # locked before the first row.
                        try:

                            with probe.cursor() as cur:

                                cur.execute(
                                    """
                                    SELECT id
                                    FROM pdf_imports
                                    WHERE id = %s
                                    FOR UPDATE NOWAIT
                                    """,
                                    (
                                        second["import_id"],
                                    ),
                                )

                                self.assertIsNotNone(
                                    cur.fetchone()
                                )

                        finally:

                            probe.rollback()

                        for item in ordered:

                            self.assertEqual(
                                self.expiration_snapshot(
                                    observer,
                                    item,
                                ),
                                before[item["import_id"]],
                            )

                        blocker.commit()

                    finally:

                        blocker.rollback()

                    self.assertEqual(
                        future.result(timeout=12),
                        {
                            "expired": 2,
                            "timed_out": 0,
                        },
                    )

                for item in ordered:

                    after = self.expiration_snapshot(
                        observer,
                        item,
                    )

                    self.assert_expiration_transition(
                        before[item["import_id"]],
                        after,
                        expected_status="expired",
                    )

                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 0,
                        "timed_out": 0,
                    },
                )

    def test_g8_expiration_atomic_rollback(self):
        """Both expiration updates belong to one transaction."""

        from contextlib import ExitStack
        from unittest.mock import patch
        from app import pdf_import_repository as repository

        with ExitStack() as stack:

            expired = stack.enter_context(
                self.article_fixture(
                    with_image=True,
                )
            )

            timed_out = stack.enter_context(
                self.article_fixture()
            )

            self.prepare_expiration_fixture(
                expired,
                status="ready",
                expires_in=-60,
            )

            self.prepare_expiration_fixture(
                timed_out,
                status="processing",
                expires_in=3600,
                lease_in=-60,
            )

            with (
                self.connection() as writer,
                self.connection() as observer,
            ):

                observer.autocommit = True

                expired_before = (
                    self.expiration_snapshot(
                        observer,
                        expired,
                    )
                )

                timeout_before = (
                    self.expiration_snapshot(
                        observer,
                        timed_out,
                    )
                )

                original_execute = repository.db.execute

                update_count = 0

                def fail_second_update(
                    sql,
                    *args,
                    **kwargs,
                ):

                    nonlocal update_count

                    normalized = " ".join(
                        sql.lower().split()
                    )

                    if not normalized.startswith(
                        "update pdf_imports"
                    ):

                        return original_execute(
                            sql,
                            *args,
                            **kwargs,
                        )

                    update_count += 1

                    self.assertIs(
                        kwargs.get("conn"),
                        writer,
                    )

                    if update_count == 1:

                        result = original_execute(
                            sql,
                            *args,
                            **kwargs,
                        )

                        self.assertEqual(result, 1)

                        return result

                    if update_count == 2:

                        # The first update has already
                        # modified the writer transaction.
                        intermediate = (
                            self.expiration_snapshot(
                                writer,
                                expired,
                            )
                        )

                        self.assert_expiration_transition(
                            expired_before,
                            intermediate,
                            expected_status="expired",
                        )

                        self.assertEqual(
                            self.expiration_snapshot(
                                writer,
                                timed_out,
                            ),
                            timeout_before,
                        )

                        # Other connections cannot see
                        # the uncommitted first update.
                        self.assertEqual(
                            self.expiration_snapshot(
                                observer,
                                expired,
                            ),
                            expired_before,
                        )

                        self.assertEqual(
                            self.expiration_snapshot(
                                observer,
                                timed_out,
                            ),
                            timeout_before,
                        )

                        # Raise an actual PostgreSQL error.
                        with writer.cursor() as cur:

                            cur.execute("SELECT 1 / 0")

                        self.fail(
                            "Expected PostgreSQL error"
                        )

                    self.fail(
                        "Unexpected extra expiration update"
                    )

                with patch.object(
                    repository.db,
                    "transaction",
                    side_effect=lambda: (
                        self.controlled_repository_transaction(
                            writer
                        )
                    ),
                ):

                    with patch.object(
                        repository.db,
                        "execute",
                        side_effect=fail_second_update,
                    ):

                        with self.assertRaises(
                            infrastructure.integration
                            .psycopg2.errors.DivisionByZero
                        ):

                            # Exercise the repository-owned
                            # transaction entry point.
                            repository.expire_stale_imports()

                self.assertEqual(update_count, 2)

                # The controlled transaction must have
                # rolled back both changes and released locks.
                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        expired,
                    ),
                    expired_before,
                )

                self.assertEqual(
                    self.expiration_snapshot(
                        observer,
                        timed_out,
                    ),
                    timeout_before,
                )

                # The same connection must remain usable.
                with writer.cursor() as cur:

                    cur.execute("SELECT 1")

                    self.assertEqual(
                        cur.fetchone()[0],
                        1,
                    )

                writer.rollback()

                # Retry without injected failure.
                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 1,
                        "timed_out": 1,
                    },
                )

                expired_after = (
                    self.expiration_snapshot(
                        observer,
                        expired,
                    )
                )

                timeout_after = (
                    self.expiration_snapshot(
                        observer,
                        timed_out,
                    )
                )

                self.assert_expiration_transition(
                    expired_before,
                    expired_after,
                    expected_status="expired",
                )

                self.assert_expiration_transition(
                    timeout_before,
                    timeout_after,
                    expected_status="failed",
                )

                self.assertEqual(
                    len(expired_after["images"]),
                    1,
                )

                self.assertEqual(
                    self.run_expiration(),
                    {
                        "expired": 0,
                        "timed_out": 0,
                    },
                )


if __name__ == "__main__":
    unittest.main()
