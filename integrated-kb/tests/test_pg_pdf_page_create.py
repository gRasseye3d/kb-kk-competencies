"""Real HTTP-handler transactions in a guarded disposable PostgreSQL DB."""

import hashlib
import io
import json
import os
import secrets
import unittest

from contextlib import contextmanager
from uuid import uuid4

import test_pg_testing_integration as integration
import test_pg_pdf_import_concurrency as infrastructure


@unittest.skipUnless(
    os.environ.get("DATABASE_URL")
    and os.environ.get("KB_IT_CONCURRENCY") == "1",
    "Requires an explicitly enabled disposable PostgreSQL database",
)
class PDFPageCreatePGTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        integration.PublishedTestApiIntegration.setUpClass.__func__(
            cls
        )

    connection = (
        infrastructure.PDFImportConcurrencyPGTests.connection
    )

    @contextmanager
    def user_fixture(self, *, competency=None):
        """Create a committed user, private space and real session."""

        suffix = uuid4().hex
        user_id = str(uuid4())
        space_id = str(uuid4())
        department_id = str(uuid4()) if competency else None
        profile_id = str(uuid4()) if competency else None

        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)

        token_hash = hashlib.sha256(
            token.encode()
        ).hexdigest()

        label = "pdf_pg_" + suffix

        with self.connection() as conn:
            with conn.cursor() as cur:

                cur.execute(
                    """
                    INSERT INTO users (
                        id, email, username, display_name
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        user_id,
                        suffix + "@example.invalid",
                        "pdf_pg_" + suffix,
                        "PDF page create PG user",
                    ),
                )

                cur.execute(
                    """
                    INSERT INTO spaces (
                        id, space_key, name,
                        owner_id, visibility
                    )
                    VALUES (%s, %s, %s, %s, 'private')
                    """,
                    (
                        space_id,
                        "PDF_PG_" + suffix,
                        "PDF page create PG space",
                        user_id,
                    ),
                )

                cur.execute(
                    """
                    INSERT INTO sessions (
                        token, user_id,
                        csrf_token, expires_at
                    )
                    VALUES (
                        %s, %s, %s,
                        now() + interval '1 hour'
                    )
                    """,
                    (token_hash, user_id, csrf),
                )

                if competency:
                    cur.execute('INSERT INTO departments(id,code,name) VALUES(%s,%s,%s)',
                                (department_id, 'pdf_pg_' + suffix, 'PDF PG department'))
                    cur.execute('UPDATE users SET department_id=%s WHERE id=%s', (department_id, user_id))
                    cur.execute("""INSERT INTO competency_profiles
                        (id,department_id,name,status,is_active,approved_by,approved_at)
                        VALUES(%s,%s,'PDF PG approved map','approved',TRUE,%s,now())""",
                                (profile_id, department_id, user_id))
                    cur.execute('INSERT INTO profile_competencies(profile_id,competency_id,target_level) VALUES(%s,%s,2)',
                                (profile_id, competency['id']))

            conn.commit()

        fixture = {
            "user_id": user_id,
            "space_id": space_id,
            "token": token,
            "csrf": csrf,
            "label": label,
        }

        try:
            yield fixture

        finally:
            with self.connection() as conn:
                with conn.cursor() as cur:

                    cur.execute(
                        """
                        DELETE FROM audit_log
                        WHERE actor_id = %s
                        """,
                        (user_id,),
                    )

                    # Remove material metadata before deleting pages.
                    cur.execute(
                        """
                        DELETE FROM pdf_import_images
                        WHERE import_id IN (
                            SELECT i.id
                            FROM pdf_imports AS i
                            JOIN pdf_uploads AS p
                                ON p.id = i.pdf_id
                            WHERE i.space_id = %s
                               OR p.uploaded_by = %s
                        )
                        """,
                        (space_id, user_id),
                    )

                    cur.execute(
                        """
                        DELETE FROM pdf_imports
                        WHERE space_id = %s
                           OR pdf_id IN (
                               SELECT id FROM pdf_uploads
                               WHERE uploaded_by = %s
                           )
                        """,
                        (space_id, user_id),
                    )

                    cur.execute(
                        """
                        DELETE FROM pdf_uploads
                        WHERE uploaded_by = %s
                        """,
                        (user_id,),
                    )

                    cur.execute(
                        """
                        DELETE FROM video_uploads
                        WHERE uploaded_by = %s
                        """,
                        (user_id,),
                    )

                    cur.execute(
                        """
                        DELETE FROM pages
                        WHERE space_id = %s
                        """,
                        (space_id,),
                    )

                    cur.execute(
                        """
                        DELETE FROM labels
                        WHERE name = %s
                        """,
                        (label,),
                    )

                    cur.execute(
                        """
                        DELETE FROM sessions
                        WHERE user_id = %s
                        """,
                        (user_id,),
                    )

                    cur.execute(
                        """
                        DELETE FROM spaces
                        WHERE id = %s
                        """,
                        (space_id,),
                    )

                    if competency:
                        # The approved profile requires approved_by to remain set.
                        # Deleting it also cascades its profile_competencies links.
                        cur.execute('DELETE FROM competency_profiles WHERE id=%s', (profile_id,))

                    cur.execute(
                        """
                        DELETE FROM users
                        WHERE id = %s
                        """,
                        (user_id,),
                    )

                    if competency:
                        cur.execute('DELETE FROM departments WHERE id=%s', (department_id,))

                conn.commit()


    def create_pdf(self, fixture):
        """Create committed metadata for an unbound PDF."""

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
                        "fixture.pdf",
                        pdf_id.replace("-", "") + ".pdf",
                        1024,
                        "a" * 64,
                    ),
                )

            conn.commit()

        return {
            "pdf_id": pdf_id,
            "html": f'<div data-pdf-id="{pdf_id}"></div>',
        }

    def create_pdf_import(self, fixture):
        """Create a committed ready import at revision 3."""

        pdf_id = str(uuid4())
        import_id = str(uuid4())

        html = (
            "<p>Imported article text</p>"
            f'<div data-pdf-id="{pdf_id}"></div>'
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
                        pdf_id,
                        fixture["user_id"],
                        "imported.pdf",
                        pdf_id.replace("-", "") + ".pdf",
                        2048,
                        "b" * 64,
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
                        %s, %s, 2,
                        clock_timestamp()
                    )
                    """,
                    (
                        import_id,
                        pdf_id,
                        fixture["space_id"],
                        "Imported PG article",
                        html,
                    ),
                )

            conn.commit()

        return {
            "pdf_id": pdf_id,
            "import_id": import_id,
            "revision": 3,
            "html": html,
        }

    def create_pdf_image(self, fixture, material):
        """Register an image and append it to the ready preview."""

        image_id = str(uuid4())

        checksum = uuid4().hex + uuid4().hex

        image_html = (
            f'<img src="/api/pdf-images/{image_id}">'
        )

        with self.connection() as conn:
            with conn.cursor() as cur:

                cur.execute(
                    """
                    SELECT i.preview_html, i.revision
                    FROM pdf_imports AS i
                    JOIN pdf_uploads AS p
                        ON p.id = i.pdf_id
                    WHERE i.id = %s
                      AND i.space_id = %s
                      AND p.uploaded_by = %s
                      AND i.status = 'ready'
                    FOR UPDATE OF i
                    """,
                    (
                        material["import_id"],
                        fixture["space_id"],
                        fixture["user_id"],
                    ),
                )

                row = cur.fetchone()

                self.assertIsNotNone(row)

                preview, revision = row

                self.assertEqual(
                    revision,
                    material["revision"],
                )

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
                        material["import_id"],
                        checksum + ".png",
                        image_id.replace("-", "") + ".png",
                        checksum,
                    ),
                )

                html = preview + image_html

                cur.execute(
                    """
                    UPDATE pdf_imports
                    SET preview_html = %s
                    WHERE id = %s
                    """,
                    (
                        html,
                        material["import_id"],
                    ),
                )

                self.assertEqual(cur.rowcount, 1)

            conn.commit()

        return {
            **material,
            "image_id": image_id,
            "image_html": image_html,
            "html": html,
        }

    def create_video(self, fixture):
        """Create committed metadata for an unbound video."""

        video_id = str(uuid4())

        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO video_uploads (
                        id,
                        uploaded_by,
                        filename,
                        storage_name,
                        media_type,
                        byte_size
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        'video/mp4', 1024
                    )
                    """,
                    (
                        video_id,
                        fixture["user_id"],
                        "fixture.mp4",
                        video_id.replace("-", "") + ".mp4",
                    ),
                )

            conn.commit()

        return {
            "video_id": video_id,
            "html": (
                f'<video src="/api/videos/{video_id}" '
                'controls></video>'
            ),
        }

    def call_create(
        self,
        fixture,
        *,
        expected_status="200 OK",
        **overrides,
    ):
        """Call the real WSGI application without DB mocks."""

        from app.auth import cookie_name

        payload = {
            "csrf": fixture["csrf"],
            "space_id": fixture["space_id"],
            "title": "PDF PG article",
            "content": "<p>Ordinary article</p>",
            "labels": [fixture["label"]],
        }

        payload.update(overrides)

        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        scheme = (
            "http"
            if os.environ.get("KB_DEV_HTTP_COOKIE") == "1"
            else "https"
        )

        environ = {
            "REQUEST_METHOD": "POST",
            "SCRIPT_NAME": "",
            "PATH_INFO": "/api/pages",
            "QUERY_STRING": "",
            "SERVER_NAME": "localhost",
            "SERVER_PORT": (
                "80" if scheme == "http" else "443"
            ),
            "SERVER_PROTOCOL": "HTTP/1.1",
            "REMOTE_ADDR": "127.0.0.1",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(body)),
            "HTTP_COOKIE": (
                f'{cookie_name()}={fixture["token"]}'
            ),
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": scheme,
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False,
            "wsgi.multiprocess": False,
            "wsgi.run_once": False,
        }

        responses = []

        def start_response(status, headers, exc_info=None):
            responses.append((status, headers))

        result = self.application(
            environ,
            start_response,
        )

        try:
            raw = b"".join(result)
        finally:
            if hasattr(result, "close"):
                result.close()

        self.assertEqual(len(responses), 1)

        status, headers = responses[0]
        headers = {
            key.lower(): value
            for key, value in headers
        }

        self.assertIn(
            "application/json",
            headers.get("content-type", ""),
        )

        self.assertEqual(
            headers.get("cache-control"),
            "no-store",
        )

        self.assertEqual(
            headers.get("x-content-type-options"),
            "nosniff",
        )

        data = json.loads(raw.decode("utf-8"))

        self.assertEqual(
            status,
            expected_status,
            data,
        )

        return data


    def fetch_rows(self, sql, params=()):
        """Read committed state through an independent connection."""

        with self.connection() as observer:
            with observer.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()

    def snapshot_import(self, material):
        """Capture import and original PDF metadata."""

        rows = self.fetch_rows(
            """
            SELECT
                to_jsonb(i),
                to_jsonb(p)
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE i.id = %s
            """,
            (material["import_id"],),
        )

        self.assertEqual(len(rows), 1)

        imported, pdf = rows[0]

        self.assertEqual(
            str(imported["pdf_id"]),
            material["pdf_id"],
        )

        return {
            "import": imported,
            "pdf": pdf,
        }

    def snapshot_images(self, material):
        """Capture all registered image metadata."""

        rows = self.fetch_rows(
            """
            SELECT to_jsonb(img)
            FROM pdf_import_images AS img
            WHERE import_id = %s
            ORDER BY id
            """,
            (material["import_id"],),
        )

        return [row[0] for row in rows]

    def snapshot_pdf(self, material):
        """Capture ordinary or imported PDF metadata."""

        rows = self.fetch_rows(
            """
            SELECT to_jsonb(p)
            FROM pdf_uploads AS p
            WHERE id = %s
            """,
            (material["pdf_id"],),
        )

        self.assertEqual(len(rows), 1)

        return rows[0][0]

    def snapshot_video(self, material):
        """Capture video metadata."""

        rows = self.fetch_rows(
            """
            SELECT to_jsonb(v)
            FROM video_uploads AS v
            WHERE id = %s
            """,
            (material["video_id"],),
        )

        self.assertEqual(len(rows), 1)

        return rows[0][0]

    def snapshot_article_state(self, fixture):
        """Capture committed article-related rows consistently."""

        space_id = fixture["space_id"]
        user_id = fixture["user_id"]
        label = fixture["label"]

        with self.connection() as observer:
            with observer.cursor() as cur:

                cur.execute(
                    """
                    SET TRANSACTION
                        ISOLATION LEVEL REPEATABLE READ,
                        READ ONLY
                    """
                )

                queries = {
                    "pages": (
                        """
                        SELECT to_jsonb(p)
                        FROM pages AS p
                        WHERE space_id = %s
                        ORDER BY id
                        """,
                        (space_id,),
                    ),
                    "revisions": (
                        """
                        SELECT to_jsonb(r)
                        FROM page_revisions AS r
                        JOIN pages AS p
                            ON p.id = r.page_id
                        WHERE p.space_id = %s
                        ORDER BY r.page_id, r.version
                        """,
                        (space_id,),
                    ),
                    "page_labels": (
                        """
                        SELECT to_jsonb(pl)
                        FROM page_labels AS pl
                        JOIN pages AS p
                            ON p.id = pl.page_id
                        WHERE p.space_id = %s
                        ORDER BY pl.page_id, pl.label_id
                        """,
                        (space_id,),
                    ),
                    "labels": (
                        """
                        SELECT to_jsonb(l)
                        FROM labels AS l
                        WHERE name = %s
                        ORDER BY id
                        """,
                        (label,),
                    ),
                    "audit": (
                        """
                        SELECT to_jsonb(a)
                        FROM audit_log AS a
                        WHERE actor_id = %s
                        AND action = 'page.create'
                        ORDER BY id
                        """,
                        (user_id,),
                    ),
                }

                state = {}

                for name, (sql, params) in queries.items():
                    cur.execute(sql, params)

                    state[name] = [
                        row[0]
                        for row in cur.fetchall()
                    ]

                return state

    def assert_import_saved(self, material, page_id):
        """Assert committed permanent import binding."""

        state = self.snapshot_import(material)

        imported = state["import"]
        pdf = state["pdf"]

        self.assertEqual(
            imported["status"],
            "saved",
        )

        self.assertEqual(
            imported["revision"],
            material["revision"] + 1,
        )

        self.assertEqual(
            pdf["page_id"],
            str(page_id),
        )

        return state

    def assert_import_ready(self, material):
        """Assert that an import remains ready and unbound."""

        state = self.snapshot_import(material)

        imported = state["import"]
        pdf = state["pdf"]

        self.assertEqual(
            imported["status"],
            "ready",
        )

        self.assertEqual(
            imported["revision"],
            material["revision"],
        )

        self.assertIsNone(pdf["page_id"])

        return state

    def assert_pdf_bound(self, material, page_id):
        """Assert the committed PDF page reference."""

        state = self.snapshot_pdf(material)

        expected = (
            None
            if page_id is None
            else str(page_id)
        )

        self.assertEqual(
            state["page_id"],
            expected,
        )

        return state

    def assert_video_bound(self, material, page_id):
        """Assert the committed video page reference."""

        state = self.snapshot_video(material)

        expected = (
            None
            if page_id is None
            else str(page_id)
        )

        self.assertEqual(
            state["page_id"],
            expected,
        )

        return state

    def test_create_ordinary_article_real_transaction(self):
        """The response must represent committed article data."""

        with self.user_fixture() as fixture:

            result = self.call_create(fixture)

            page_id = result["id"]

            with self.connection() as observer:
                with observer.cursor() as cur:

                    cur.execute(
                        """
                        SELECT
                            space_id::text,
                            created_by::text,
                            updated_by::text,
                            title,
                            status,
                            current_version
                        FROM pages
                        WHERE id = %s
                        """,
                        (page_id,),
                    )

                    self.assertEqual(
                        cur.fetchone(),
                        (
                            fixture["space_id"],
                            fixture["user_id"],
                            fixture["user_id"],
                            "PDF PG article",
                            "draft",
                            1,
                        ),
                    )

                    cur.execute(
                        """
                        SELECT
                            version,
                            title,
                            content,
                            editor_id::text,
                            competency_id
                        FROM page_revisions
                        WHERE page_id = %s
                        ORDER BY version
                        """,
                        (page_id,),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [
                            (
                                1,
                                "PDF PG article",
                                {
                                    "html":
                                    "<p>Ordinary article</p>"
                                },
                                fixture["user_id"],
                                None,
                            )
                        ],
                    )

                    cur.execute(
                        """
                        SELECT l.name
                        FROM page_labels AS pl
                        JOIN labels AS l
                            ON l.id = pl.label_id
                        WHERE pl.page_id = %s
                        """,
                        (page_id,),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [(fixture["label"],)],
                    )

                    cur.execute(
                        """
                        SELECT
                            actor_id::text,
                            action,
                            object_type,
                            event_data
                        FROM audit_log
                        WHERE object_id = %s
                        AND action = 'page.create'
                        """,
                        (page_id,),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [
                            (
                                fixture["user_id"],
                                "page.create",
                                "page",
                                {},
                            )
                        ],
                    )



    def assert_created_article(
        self,
        fixture,
        page_id,
        html,
        title="PDF PG article",
    ):
        """Verify the committed article and related records."""

        from app import content as safe_content

        expected_html = safe_content.clean(html)

        state = self.snapshot_article_state(fixture)

        self.assertEqual(len(state["pages"]), 1)
        self.assertEqual(len(state["revisions"]), 1)
        self.assertEqual(len(state["page_labels"]), 1)
        self.assertEqual(len(state["labels"]), 1)
        self.assertEqual(len(state["audit"]), 1)

        page = state["pages"][0]
        revision = state["revisions"][0]
        page_label = state["page_labels"][0]
        label = state["labels"][0]
        audit = state["audit"][0]

        self.assertEqual(page["id"], str(page_id))

        self.assertEqual(
            page["space_id"],
            fixture["space_id"],
        )

        self.assertEqual(
            page["created_by"],
            fixture["user_id"],
        )

        self.assertEqual(
            page["updated_by"],
            fixture["user_id"],
        )

        self.assertEqual(page["title"], title)
        self.assertEqual(page["status"], "draft")
        self.assertEqual(page["current_version"], 1)
        self.assertIsNone(page["deleted_at"])

        self.assertEqual(
            revision["page_id"],
            str(page_id),
        )

        self.assertEqual(revision["version"], 1)
        self.assertEqual(revision["title"], title)

        self.assertEqual(
            revision["editor_id"],
            fixture["user_id"],
        )

        self.assertIsNone(
            revision["competency_id"],
        )

        self.assertEqual(
            revision["content"],
            {"html": expected_html},
        )

        self.assertEqual(
            label["name"],
            fixture["label"],
        )

        self.assertEqual(
            page_label["page_id"],
            str(page_id),
        )

        self.assertEqual(
            page_label["label_id"],
            label["id"],
        )

        self.assertEqual(
            audit["actor_id"],
            fixture["user_id"],
        )

        self.assertEqual(
            audit["action"],
            "page.create",
        )

        self.assertEqual(
            audit["object_type"],
            "page",
        )

        self.assertEqual(
            audit["object_id"],
            str(page_id),
        )

        self.assertEqual(
            audit["event_data"],
            {},
        )

        return state

    def test_create_article_with_ordinary_pdf(self):
        """An ordinary PDF remains compatible with article creation."""

        from app.pdf_links import extract_pdf_ids

        with self.user_fixture() as fixture:

            material = self.create_pdf(fixture)

            before = self.assert_pdf_bound(
                material,
                None,
            )

            html = (
                "<p>Article with ordinary PDF</p>"
                + material["html"]
            )

            result = self.call_create(
                fixture,
                content=html,
            )

            page_id = result["id"]

            state = self.assert_created_article(
                fixture,
                page_id,
                html,
            )

            after = self.assert_pdf_bound(
                material,
                page_id,
            )

            expected = {
                **before,
                "page_id": str(page_id),
            }

            self.assertEqual(after, expected)

            stored_html = (
                state["revisions"][0]["content"]["html"]
            )

            self.assertEqual(
                set(extract_pdf_ids(stored_html)),
                {material["pdf_id"]},
            )

            imports = self.fetch_rows(
                """
                SELECT id
                FROM pdf_imports
                WHERE pdf_id = %s
                """,
                (material["pdf_id"],),
            )

            self.assertEqual(imports, [])

    def test_create_article_with_ready_import(self):
        """A ready import becomes permanently bound and saved."""

        from app.pdf_links import extract_pdf_ids

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(
                fixture,
            )

            before = self.assert_import_ready(
                material,
            )

            self.assertEqual(
                self.snapshot_images(material),
                [],
            )

            result = self.call_create(
                fixture,
                content=material["html"],
                pdf_import_revisions={
                    material["import_id"]:
                    material["revision"],
                },
            )

            page_id = result["id"]

            state = self.assert_created_article(
                fixture,
                page_id,
                material["html"],
            )

            after = self.assert_import_saved(
                material,
                page_id,
            )

            expected_pdf = {
                **before["pdf"],
                "page_id": str(page_id),
            }

            self.assertEqual(
                after["pdf"],
                expected_pdf,
            )

            expected_import = {
                **before["import"],
                "status": "saved",
                "revision": material["revision"] + 1,
                "updated_at":
                    after["import"]["updated_at"],
            }

            self.assertEqual(
                after["import"],
                expected_import,
            )

            self.assertEqual(
                self.snapshot_images(material),
                [],
            )

            stored_html = (
                state["revisions"][0]["content"]["html"]
            )

            self.assertEqual(
                set(extract_pdf_ids(stored_html)),
                {material["pdf_id"]},
            )



    def assert_import_metadata_transition(
        self,
        material,
        before,
        page_id,
    ):
        """Verify that binding changes only permitted metadata."""

        after = self.assert_import_saved(
            material,
            page_id,
        )

        expected_pdf = {
            **before["pdf"],
            "page_id": str(page_id),
        }

        self.assertEqual(
            after["pdf"],
            expected_pdf,
        )

        expected_import = {
            **before["import"],
            "status": "saved",
            "revision": material["revision"] + 1,
            "updated_at":
                after["import"]["updated_at"],
        }

        self.assertEqual(
            after["import"],
            expected_import,
        )

        return after

    def assert_saved_article_references(
        self,
        state,
        pdf_ids,
        image_ids,
    ):
        """Check actual references in the committed article."""

        from app.pdf_links import extract_pdf_ids
        from app.pdf_image_references import (
            extract_pdf_image_ids,
        )

        html = (
            state["revisions"][0]["content"]["html"]
        )

        self.assertEqual(
            set(extract_pdf_ids(html)),
            set(pdf_ids),
        )

        self.assertEqual(
            set(extract_pdf_image_ids(html)),
            set(image_ids),
        )

        return html

    def test_create_article_with_single_import_image(self):
        """Save a ready import containing one registered image."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(
                fixture,
            )

            material = self.create_pdf_image(
                fixture,
                material,
            )

            before = self.assert_import_ready(
                material,
            )

            images_before = self.snapshot_images(
                material,
            )

            self.assertEqual(
                len(images_before),
                1,
            )

            self.assertEqual(
                images_before[0]["id"],
                material["image_id"],
            )

            result = self.call_create(
                fixture,
                content=material["html"],
                pdf_import_revisions={
                    material["import_id"]:
                    material["revision"],
                },
            )

            page_id = result["id"]

            state = self.assert_created_article(
                fixture,
                page_id,
                material["html"],
            )

            self.assert_import_metadata_transition(
                material,
                before,
                page_id,
            )

            self.assertEqual(
                self.snapshot_images(material),
                images_before,
            )

            self.assert_saved_article_references(
                state,
                {material["pdf_id"]},
                {material["image_id"]},
            )

    def test_create_article_with_multiple_import_images(self):
        """Save all registered images of one ready import."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(
                fixture,
            )

            image_ids = set()

            for _ in range(3):
                material = self.create_pdf_image(
                    fixture,
                    material,
                )

                image_ids.add(
                    material["image_id"],
                )

            self.assertEqual(
                len(image_ids),
                3,
            )

            before = self.assert_import_ready(
                material,
            )

            images_before = self.snapshot_images(
                material,
            )

            self.assertEqual(
                len(images_before),
                3,
            )

            self.assertEqual(
                {
                    image["id"]
                    for image in images_before
                },
                image_ids,
            )

            result = self.call_create(
                fixture,
                content=material["html"],
                pdf_import_revisions={
                    material["import_id"]:
                    material["revision"],
                },
            )

            page_id = result["id"]

            state = self.assert_created_article(
                fixture,
                page_id,
                material["html"],
            )

            self.assert_import_metadata_transition(
                material,
                before,
                page_id,
            )

            self.assertEqual(
                self.snapshot_images(material),
                images_before,
            )

            self.assert_saved_article_references(
                state,
                {material["pdf_id"]},
                image_ids,
            )

    def test_create_article_after_removing_import_image(self):
        """Allow removing an image without losing other materials."""

        from app.pdf_image_references import (
            extract_pdf_image_ids,
        )

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(
                fixture,
            )

            registered = []

            for _ in range(3):
                material = self.create_pdf_image(
                    fixture,
                    material,
                )

                registered.append(
                    (
                        material["image_id"],
                        material["image_html"],
                    ),
                )

            all_image_ids = {
                image_id
                for image_id, _ in registered
            }

            self.assertEqual(
                len(all_image_ids),
                3,
            )

            removed_id, removed_html = registered[1]

            self.assertEqual(
                material["html"].count(
                    removed_html,
                ),
                1,
            )

            edited_html = material["html"].replace(
                removed_html,
                "",
                1,
            )

            expected_image_ids = (
                all_image_ids - {removed_id}
            )

            self.assertEqual(
                set(
                    extract_pdf_image_ids(
                        material["html"],
                    ),
                ),
                all_image_ids,
            )

            self.assertEqual(
                set(
                    extract_pdf_image_ids(
                        edited_html,
                    ),
                ),
                expected_image_ids,
            )

            before = self.assert_import_ready(
                material,
            )

            images_before = self.snapshot_images(
                material,
            )

            self.assertEqual(
                len(images_before),
                3,
            )

            self.assertEqual(
                {
                    image["id"]
                    for image in images_before
                },
                all_image_ids,
            )

            result = self.call_create(
                fixture,
                content=edited_html,
                pdf_import_revisions={
                    material["import_id"]:
                    material["revision"],
                },
            )

            page_id = result["id"]

            state = self.assert_created_article(
                fixture,
                page_id,
                edited_html,
            )

            after = (
                self.assert_import_metadata_transition(
                    material,
                    before,
                    page_id,
                )
            )

            self.assertEqual(
                self.snapshot_images(material),
                images_before,
            )

            stored_html = (
                self.assert_saved_article_references(
                    state,
                    {material["pdf_id"]},
                    expected_image_ids,
                )
            )

            self.assertNotIn(
                removed_id,
                stored_html,
            )

            self.assertEqual(
                after["import"]["preview_html"],
                before["import"]["preview_html"],
            )



    def assert_multiple_import_save(
        self,
        fixture,
        materials,
        html,
        revisions,
    ):
        """Verify permanent binding of several independent imports."""

        self.assertGreaterEqual(len(materials), 2)

        import_ids = {
            material["import_id"]
            for material in materials
        }

        pdf_ids = {
            material["pdf_id"]
            for material in materials
        }

        self.assertEqual(
            len(import_ids),
            len(materials),
        )

        self.assertEqual(
            len(pdf_ids),
            len(materials),
        )

        self.assertEqual(
            set(revisions),
            import_ids,
        )

        before = {}
        images_before = {}
        expected_image_ids = set()

        for material in materials:

            import_id = material["import_id"]

            before[import_id] = (
                self.assert_import_ready(material)
            )

            images_before[import_id] = (
                self.snapshot_images(material)
            )

            expected_image_ids.update(
                image["id"]
                for image in images_before[import_id]
            )

        result = self.call_create(
            fixture,
            content=html,
            pdf_import_revisions=revisions,
        )

        page_id = result["id"]

        state = self.assert_created_article(
            fixture,
            page_id,
            html,
        )

        for material in materials:

            import_id = material["import_id"]

            self.assert_import_metadata_transition(
                material,
                before[import_id],
                page_id,
            )

            self.assertEqual(
                self.snapshot_images(material),
                images_before[import_id],
            )

        self.assert_saved_article_references(
            state,
            pdf_ids,
            expected_image_ids,
        )

        rows = self.fetch_rows(
            """
            SELECT id::text
            FROM pdf_uploads
            WHERE page_id = %s
            ORDER BY id
            """,
            (page_id,),
        )

        self.assertEqual(
            {row[0] for row in rows},
            pdf_ids,
        )

        rows = self.fetch_rows(
            """
            SELECT i.id::text
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE p.page_id = %s
              AND i.status = 'saved'
            ORDER BY i.id
            """,
            (page_id,),
        )

        self.assertEqual(
            {row[0] for row in rows},
            import_ids,
        )

        return state

    def test_create_article_with_two_ready_imports(self):
        """Bind two independent ready imports to one article."""

        with self.user_fixture() as fixture:

            materials = [
                self.create_pdf_import(fixture)
                for _ in range(2)
            ]

            for material in materials:
                self.assertEqual(
                    self.snapshot_images(material),
                    [],
                )

            html = (
                "<h2>First imported document</h2>"
                + materials[0]["html"]
                + "<h2>Second imported document</h2>"
                + materials[1]["html"]
            )

            revisions = {
                material["import_id"]:
                material["revision"]
                for material in materials
            }

            self.assert_multiple_import_save(
                fixture,
                materials,
                html,
                revisions,
            )

    def test_create_article_with_three_imports_and_images(self):
        """Preserve images from three independent imports."""

        with self.user_fixture() as fixture:

            materials = []
            image_ids = set()

            for image_count in (1, 2, 3):

                material = self.create_pdf_import(
                    fixture,
                )

                for _ in range(image_count):

                    material = self.create_pdf_image(
                        fixture,
                        material,
                    )

                    image_ids.add(
                        material["image_id"],
                    )

                self.assertEqual(
                    len(self.snapshot_images(material)),
                    image_count,
                )

                materials.append(material)

            self.assertEqual(len(materials), 3)
            self.assertEqual(len(image_ids), 6)

            html = "".join(
                "<h2>Imported document "
                + str(index)
                + "</h2>"
                + material["html"]
                for index, material in enumerate(
                    materials,
                    start=1,
                )
            )

            revisions = {
                material["import_id"]:
                material["revision"]
                for material in materials
            }

            state = self.assert_multiple_import_save(
                fixture,
                materials,
                html,
                revisions,
            )

            self.assert_saved_article_references(
                state,
                {
                    material["pdf_id"]
                    for material in materials
                },
                image_ids,
            )

    def test_create_article_with_reverse_order_imports(self):
        """Accept imports and revisions in reverse UUID order."""

        with self.user_fixture() as fixture:

            materials = [
                self.create_pdf_import(fixture)
                for _ in range(3)
            ]

            materials = sorted(
                materials,
                key=lambda item: item["import_id"],
                reverse=True,
            )

            import_ids = [
                material["import_id"]
                for material in materials
            ]

            self.assertEqual(
                import_ids,
                sorted(import_ids, reverse=True),
            )

            self.assertNotEqual(
                import_ids,
                sorted(import_ids),
            )

            html = "".join(
                material["html"]
                for material in materials
            )

            revisions = {
                material["import_id"]:
                material["revision"]
                for material in materials
            }

            self.assertEqual(
                list(revisions),
                import_ids,
            )

            self.assert_multiple_import_save(
                fixture,
                materials,
                html,
                revisions,
            )


    def assert_security_rejected(
        self,
        fixture,
        html,
        revisions,
        expected_status,
        expected_error,
        *,
        imports=(),
        pdfs=(),
        videos=(),
        other_fixtures=(),
        expected_code="pdf_import_conflict",
        **overrides,
    ):
        """Verify a rejected HTTP request leaves committed state unchanged."""

        fixtures = (fixture, *other_fixtures)

        def snapshot():
            return {
                "articles": [
                    self.snapshot_article_state(item)
                    for item in fixtures
                ],
                "imports": [
                    self.snapshot_import(item)
                    for item in imports
                ],
                "images": [
                    self.snapshot_images(item)
                    for item in imports
                ],
                "pdfs": [
                    self.snapshot_pdf(item)
                    for item in pdfs
                ],
                "videos": [
                    self.snapshot_video(item)
                    for item in videos
                ],
            }

        before = snapshot()

        payload = {
            "content": html,
            "pdf_import_revisions": revisions,
        }

        payload.update(overrides)

        response = self.call_create(
            fixture,
            expected_status=expected_status,
            **payload,
        )

        self.assertIsInstance(response, dict)

        self.assertNotIn("id", response)

        self.assertEqual(
            response.get("error"),
            expected_error,
        )

        if expected_status.startswith("409 "):
            self.assertEqual(
                response.get("code"),
                expected_code,
            )
        else:
            self.assertNotIn("code", response)

        after = snapshot()

        self.assertEqual(
            after,
            before,
            "Rejected article creation changed committed database state",
        )

        return response


    def test_create_rejects_foreign_import_owner(self):
        """Reject another user's import in the requested space."""

        with self.user_fixture() as actor:
            with self.user_fixture() as owner:

                foreign_fixture = {
                    **owner,
                    "space_id": actor["space_id"],
                }

                material = self.create_pdf_import(
                    foreign_fixture
                )

                material = self.create_pdf_image(
                    foreign_fixture,
                    material,
                )

                before = self.assert_import_ready(material)

                self.assertEqual(
                    before["import"]["space_id"],
                    actor["space_id"],
                )

                self.assertEqual(
                    before["pdf"]["uploaded_by"],
                    owner["user_id"],
                )

                self.assertNotEqual(
                    owner["user_id"],
                    actor["user_id"],
                )

                self.assert_security_rejected(
                    actor,
                    material["html"],
                    {
                        material["import_id"]:
                            material["revision"],
                    },
                    "403 Forbidden",
                    "Import ownership mismatch",
                    imports=(material,),
                    other_fixtures=(owner,),
                )

                self.assert_import_ready(material)


    def test_create_rejects_import_from_another_space(self):
        """Reject the actor's own import from another space."""

        with self.user_fixture() as actor:
            with self.user_fixture() as other:

                foreign_fixture = {
                    **actor,
                    "space_id": other["space_id"],
                }

                material = self.create_pdf_import(
                    foreign_fixture
                )

                material = self.create_pdf_image(
                    foreign_fixture,
                    material,
                )

                before = self.assert_import_ready(material)

                self.assertEqual(
                    before["pdf"]["uploaded_by"],
                    actor["user_id"],
                )

                self.assertEqual(
                    before["import"]["space_id"],
                    other["space_id"],
                )

                self.assertNotEqual(
                    other["space_id"],
                    actor["space_id"],
                )

                self.assert_security_rejected(
                    actor,
                    material["html"],
                    {
                        material["import_id"]:
                            material["revision"],
                    },
                    "403 Forbidden",
                    "Import belongs to another space",
                    imports=(material,),
                    other_fixtures=(other,),
                )

                self.assert_import_ready(material)


    def test_create_rejects_foreign_ordinary_pdf(self):
        """Reject an ordinary PDF owned by another user."""

        with self.user_fixture() as actor:
            with self.user_fixture() as owner:

                material = self.create_pdf(owner)

                before = self.snapshot_pdf(material)

                self.assertEqual(
                    before["uploaded_by"],
                    owner["user_id"],
                )

                self.assertIsNone(before["page_id"])

                self.assert_security_rejected(
                    actor,
                    material["html"],
                    {},
                    "403 Forbidden",
                    "PDF ownership mismatch",
                    pdfs=(material,),
                    other_fixtures=(owner,),
                )

                self.assertIsNone(
                    self.snapshot_pdf(material)["page_id"]
                )


    def test_create_rejects_import_saved_to_another_page(self):
        """Reject reusing an import already saved to an article."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            response = self.call_create(
                fixture,
                content=material["html"],
                pdf_import_revisions={
                    material["import_id"]:
                        material["revision"],
                },
            )

            original_page_id = str(response["id"])

            self.assert_import_saved(
                material,
                original_page_id,
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {},
                "403 Forbidden",
                "Import belongs to another page",
                imports=(material,),
            )

            self.assert_import_saved(
                material,
                original_page_id,
            )


    def test_create_rejects_foreign_private_space(self):
        """Reject article creation in an inaccessible private space."""

        with self.user_fixture() as actor:
            with self.user_fixture() as owner:

                material = self.create_pdf_import(actor)

                self.assert_import_ready(material)

                self.assert_security_rejected(
                    actor,
                    material["html"],
                    {
                        material["import_id"]:
                            material["revision"],
                    },
                    "403 Forbidden",
                    "Space access denied",
                    imports=(material,),
                    other_fixtures=(owner,),
                    space_id=owner["space_id"],
                )

                self.assert_import_ready(material)


    def prepare_import_lifecycle(
        self,
        fixture,
        material,
        status,
        *,
        expired=False,
    ):
        """Prepare committed lifecycle metadata for a security test."""

        allowed = {
            "queued",
            "processing",
            "ready",
            "failed",
            "cancelled",
            "expired",
        }

        self.assertIn(status, allowed)

        if status == "expired":
            self.assertTrue(expired)

        worker_token = (
            str(uuid4())
            if status == "processing"
            else None
        )

        with self.connection() as conn:
            with conn.cursor() as cur:

                cur.execute(
                    """
                    UPDATE pdf_imports AS i
                    SET status = %s,
                        worker_token = %s::uuid,
                        lease_expires_at = CASE
                            WHEN %s = 'processing'
                            THEN clock_timestamp()
                                 + interval '1 hour'
                            ELSE NULL
                        END,
                        created_at = CASE
                            WHEN %s
                            THEN clock_timestamp()
                                 - interval '2 days'
                            ELSE i.created_at
                        END,
                        expires_at = CASE
                            WHEN %s
                            THEN clock_timestamp()
                                 - interval '1 day'
                            ELSE i.expires_at
                        END,
                        started_at = CASE
                            WHEN %s IN ('processing', 'failed')
                            THEN clock_timestamp()
                            ELSE NULL
                        END,
                        finished_at = CASE
                            WHEN %s IN ('queued', 'processing')
                            THEN NULL
                            ELSE clock_timestamp()
                        END,
                        error_code = CASE
                            WHEN %s = 'failed'
                            THEN 'fixture_failure'
                            ELSE NULL
                        END,
                        preview_html = CASE
                            WHEN %s = 'ready'
                            THEN i.preview_html
                            ELSE NULL
                        END,
                        updated_at = clock_timestamp()
                    FROM pdf_uploads AS p
                    WHERE i.id = %s
                      AND i.pdf_id = p.id
                      AND i.space_id = %s
                      AND p.uploaded_by = %s
                      AND p.page_id IS NULL
                      AND i.status = 'ready'
                      AND i.revision = %s
                    RETURNING i.id
                    """,
                    (
                        status,
                        worker_token,
                        status,
                        expired,
                        expired,
                        status,
                        status,
                        status,
                        status,
                        material["import_id"],
                        fixture["space_id"],
                        fixture["user_id"],
                        material["revision"],
                    ),
                )

                self.assertEqual(cur.rowcount, 1)

                row = cur.fetchone()

                self.assertEqual(
                    str(row[0]),
                    material["import_id"],
                )

            conn.commit()

        state = self.snapshot_import(material)

        imported = state["import"]

        self.assertEqual(
            imported["status"],
            status,
        )

        self.assertEqual(
            imported["revision"],
            material["revision"],
        )

        self.assertIsNone(
            state["pdf"]["page_id"]
        )

        if status == "processing":
            self.assertEqual(
                imported["worker_token"],
                worker_token,
            )

            self.assertIsNotNone(
                imported["lease_expires_at"]
            )
        else:
            self.assertIsNone(
                imported["worker_token"]
            )

            self.assertIsNone(
                imported["lease_expires_at"]
            )

        rows = self.fetch_rows(
            """
            SELECT
                expires_at <= clock_timestamp(),
                expires_at > created_at,
                lease_expires_at > clock_timestamp()
            FROM pdf_imports
            WHERE id = %s
            """,
            (material["import_id"],),
        )

        self.assertEqual(len(rows), 1)

        is_expired, valid_interval, valid_lease = rows[0]

        self.assertEqual(
            is_expired,
            expired,
        )

        self.assertTrue(valid_interval)

        if status == "processing":
            self.assertTrue(valid_lease)

        return state


    def test_create_rejects_queued_import(self):
        """Reject an import waiting in the processing queue."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.prepare_import_lifecycle(
                fixture,
                material,
                "queued",
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
                imports=(material,),
            )


    def test_create_rejects_processing_import(self):
        """Reject an import with an active worker lease."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.prepare_import_lifecycle(
                fixture,
                material,
                "processing",
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
                imports=(material,),
            )


    def test_create_rejects_failed_import(self):
        """Reject an import whose conversion has failed."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.prepare_import_lifecycle(
                fixture,
                material,
                "failed",
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
                imports=(material,),
            )


    def test_create_rejects_cancelled_import(self):
        """Reject a cancelled import and preserve its image metadata."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            self.prepare_import_lifecycle(
                fixture,
                material,
                "cancelled",
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
                imports=(material,),
            )


    def test_create_rejects_expired_status_import(self):
        """Reject an import already marked as expired."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            self.prepare_import_lifecycle(
                fixture,
                material,
                "expired",
                expired=True,
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
                imports=(material,),
            )


    def test_create_rejects_expired_ready_import(self):
        """Reject a ready import whose deadline has passed."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            state = self.prepare_import_lifecycle(
                fixture,
                material,
                "ready",
                expired=True,
            )

            self.assertEqual(
                state["import"]["preview_html"],
                material["html"],
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
                imports=(material,),
            )


    def assert_revision_rejected(
        self,
        fixture,
        materials,
        expected_status,
        *,
        revisions=None,
        omit_revisions=False,
    ):
        """Reject invalid revisions without changing committed data."""

        self.assertTrue(materials)

        for material in materials:
            self.assert_import_ready(material)

        def snapshot():
            return {
                "article": self.snapshot_article_state(
                    fixture
                ),
                "imports": [
                    self.snapshot_import(material)
                    for material in materials
                ],
                "images": [
                    self.snapshot_images(material)
                    for material in materials
                ],
            }

        before = snapshot()

        payload = {
            "content": "".join(
                material["html"]
                for material in materials
            ),
        }

        if omit_revisions:
            self.assertIsNone(revisions)
        else:
            self.assertIsInstance(revisions, dict)

            payload["pdf_import_revisions"] = revisions

        response = self.call_create(
            fixture,
            expected_status=expected_status,
            **payload,
        )

        self.assertIsInstance(response, dict)

        self.assertNotIn("id", response)

        error = response.get("error")

        self.assertIsInstance(error, str)
        self.assertTrue(error.strip())

        if expected_status == "409 Conflict":
            self.assertEqual(
                response.get("code"),
                "pdf_import_conflict",
            )

            self.assertEqual(
                error,
                "PDF import has changed or is unavailable",
            )

        elif expected_status == "400 Bad Request":
            self.assertNotIn("code", response)

        else:
            self.fail(
                "Unexpected revision rejection status"
            )

        after = snapshot()

        self.assertEqual(
            after,
            before,
            "Revision rejection changed committed state",
        )

        for material in materials:
            self.assert_import_ready(material)

        return response


    def test_create_rejects_missing_revision_field(self):
        """Reject a ready import when the revision field is omitted."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.assert_revision_rejected(
                fixture,
                (material,),
                "409 Conflict",
                omit_revisions=True,
            )


    def test_create_rejects_empty_revision_map(self):
        """Reject an empty revision map for a ready import."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.assert_revision_rejected(
                fixture,
                (material,),
                "409 Conflict",
                revisions={},
            )


    def test_create_rejects_extra_import_revision(self):
        """Reject a revision for an import absent from the article."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            extra = self.create_pdf_import(fixture)

            extra = self.create_pdf_image(
                fixture,
                extra,
            )

            self.assert_import_ready(extra)

            extra_before = self.snapshot_import(extra)

            images_before = self.snapshot_images(extra)

            self.assert_revision_rejected(
                fixture,
                (material,),
                "409 Conflict",
                revisions={
                    material["import_id"]:
                        material["revision"],
                    extra["import_id"]:
                        extra["revision"],
                },
            )

            self.assertEqual(
                self.snapshot_import(extra),
                extra_before,
            )

            self.assertEqual(
                self.snapshot_images(extra),
                images_before,
            )


    def test_create_rejects_stale_import_revision(self):
        """Reject a revision older than the committed revision."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            self.assert_revision_rejected(
                fixture,
                (material,),
                "409 Conflict",
                revisions={
                    material["import_id"]:
                        material["revision"] - 1,
                },
            )


    def test_create_rejects_future_import_revision(self):
        """Reject a revision newer than the committed revision."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.assert_revision_rejected(
                fixture,
                (material,),
                "409 Conflict",
                revisions={
                    material["import_id"]:
                        material["revision"] + 1,
                },
            )


    def test_create_rejects_multiple_imports_one_stale(self):
        """Reject all materials if one import revision is stale."""

        with self.user_fixture() as fixture:

            first = self.create_pdf_import(fixture)

            first = self.create_pdf_image(
                fixture,
                first,
            )

            second = self.create_pdf_import(fixture)

            second = self.create_pdf_image(
                fixture,
                second,
            )

            materials = tuple(
                sorted(
                    (first, second),
                    key=lambda item: item["import_id"],
                )
            )

            current, stale = materials

            self.assert_revision_rejected(
                fixture,
                materials,
                "409 Conflict",
                revisions={
                    current["import_id"]:
                        current["revision"],
                    stale["import_id"]:
                        stale["revision"] - 1,
                },
            )


    def test_create_rejects_multiple_imports_one_missing(self):
        """Reject all materials if one required revision is absent."""

        with self.user_fixture() as fixture:

            first = self.create_pdf_import(fixture)

            first = self.create_pdf_image(
                fixture,
                first,
            )

            second = self.create_pdf_import(fixture)

            second = self.create_pdf_image(
                fixture,
                second,
            )

            self.assert_revision_rejected(
                fixture,
                (first, second),
                "409 Conflict",
                revisions={
                    first["import_id"]:
                        first["revision"],
                },
            )


    def assert_material_rejected(
        self,
        fixture,
        html,
        revisions,
        expected_status,
        *,
        imports=(),
        pdfs=(),
    ):
        """Reject invalid materials without changing committed state."""

        def snapshot():
            return {
                "article": self.snapshot_article_state(
                    fixture
                ),
                "imports": [
                    self.snapshot_import(item)
                    for item in imports
                ],
                "images": [
                    self.snapshot_images(item)
                    for item in imports
                ],
                "pdfs": [
                    self.snapshot_pdf(item)
                    for item in pdfs
                ],
            }

        before = snapshot()

        response = self.call_create(
            fixture,
            expected_status=expected_status,
            content=html,
            pdf_import_revisions=revisions,
        )

        self.assertIsInstance(response, dict)
        self.assertNotIn("id", response)
        self.assertNotIn("code", response)

        error = response.get("error")

        self.assertIsInstance(error, str)
        self.assertTrue(error.strip())

        self.assertEqual(
            snapshot(),
            before,
            "Invalid material changed committed state",
        )

        return response


    def test_create_rejects_image_without_original_pdf(self):
        """Require the original PDF when saving imported images."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            self.assert_import_ready(material)

            response = self.assert_material_rejected(
                fixture,
                "<p>Image without original PDF</p>"
                + material["image_html"],
                {
                    material["import_id"]:
                        material["revision"],
                },
                "400 Bad Request",
                imports=(material,),
            )

            self.assertEqual(
                response["error"],
                "Original PDF attachment required",
            )

            self.assert_import_ready(material)


    def test_create_rejects_unknown_pdf_image(self):
        """Reject a protected image UUID absent from PostgreSQL."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            unknown_id = str(uuid4())

            rows = self.fetch_rows(
                """
                SELECT id
                FROM pdf_import_images
                WHERE id = %s
                """,
                (unknown_id,),
            )

            self.assertEqual(rows, [])

            html = (
                material["html"]
                + f'<img src="/api/pdf-images/{unknown_id}">'
            )

            self.assert_material_rejected(
                fixture,
                html,
                {
                    material["import_id"]:
                        material["revision"],
                },
                "403 Forbidden",
                imports=(material,),
            )

            self.assert_import_ready(material)


    def test_create_rejects_excluded_preview_image(self):
        """Reject an image registered but absent from current preview."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            first = self.create_pdf_image(
                fixture,
                material,
            )

            second = self.create_pdf_image(
                fixture,
                first,
            )

            old_html = second["html"]

            excluded_html = second["image_html"]

            self.assertEqual(
                old_html.count(excluded_html),
                1,
            )

            current_html = old_html.replace(
                excluded_html,
                "",
                1,
            )

            images_before = self.snapshot_images(second)

            self.assertEqual(len(images_before), 2)

            with self.connection() as conn:
                with conn.cursor() as cur:

                    cur.execute(
                        """
                        UPDATE pdf_imports
                        SET preview_html = %s,
                            revision = revision + 1,
                            updated_at = clock_timestamp()
                        WHERE id = %s
                          AND space_id = %s
                          AND status = 'ready'
                          AND revision = %s
                        RETURNING revision
                        """,
                        (
                            current_html,
                            second["import_id"],
                            fixture["space_id"],
                            second["revision"],
                        ),
                    )

                    self.assertEqual(cur.rowcount, 1)

                    revision = cur.fetchone()[0]

                    self.assertEqual(
                        revision,
                        second["revision"] + 1,
                    )

                conn.commit()

            current = {
                **second,
                "revision": revision,
                "html": current_html,
            }

            state = self.assert_import_ready(current)

            self.assertEqual(
                state["import"]["preview_html"],
                current_html,
            )

            self.assertEqual(
                self.snapshot_images(current),
                images_before,
            )

            self.assert_material_rejected(
                fixture,
                old_html,
                {
                    current["import_id"]:
                        current["revision"],
                },
                "403 Forbidden",
                imports=(current,),
            )

            self.assert_import_ready(current)

            self.assertEqual(
                self.snapshot_images(current),
                images_before,
            )


    def test_create_rejects_unknown_original_pdf(self):
        """Reject an attachment UUID absent from PDF metadata."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            unknown_id = str(uuid4())

            rows = self.fetch_rows(
                """
                SELECT id
                FROM pdf_uploads
                WHERE id = %s
                """,
                (unknown_id,),
            )

            self.assertEqual(rows, [])

            html = (
                material["html"]
                + f'<div data-pdf-id="{unknown_id}"></div>'
            )

            self.assert_material_rejected(
                fixture,
                html,
                {
                    material["import_id"]:
                        material["revision"],
                },
                "403 Forbidden",
                imports=(material,),
            )

            self.assert_import_ready(material)


    def test_create_rejects_image_from_import_without_its_pdf(self):
        """Require the original PDF of every referenced import."""

        with self.user_fixture() as fixture:

            first = self.create_pdf_import(fixture)

            first = self.create_pdf_image(
                fixture,
                first,
            )

            second = self.create_pdf_import(fixture)

            second = self.create_pdf_image(
                fixture,
                second,
            )

            self.assertNotEqual(
                first["pdf_id"],
                second["pdf_id"],
            )

            self.assert_import_ready(first)
            self.assert_import_ready(second)

            html = (
                first["html"]
                + second["image_html"]
            )

            response = self.assert_material_rejected(
                fixture,
                html,
                {
                    first["import_id"]:
                        first["revision"],
                    second["import_id"]:
                        second["revision"],
                },
                "400 Bad Request",
                imports=(first, second),
            )

            self.assertEqual(
                response["error"],
                "Original PDF attachment required",
            )

            self.assert_import_ready(first)
            self.assert_import_ready(second)


    @contextmanager
    def inject_sql_failure_after(
        self,
        target,
        attribute,
        *,
        verify=None,
    ):
        """Run a real operation, then fail its PostgreSQL transaction."""

        import inspect
        from unittest.mock import patch

        from app import db

        integration.guarded_dsn()

        original = getattr(target, attribute)
        signature = inspect.signature(original)

        evidence = {
            "calls": 0,
            "original_completed": 0,
            "failure_reached": 0,
            "sqlstate": None,
        }

        def wrapped(*args, **kwargs):
            evidence["calls"] += 1

            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()

            conn = bound.arguments.get("conn")

            self.assertIsNotNone(
                conn,
                "Fault injection requires a real transaction",
            )

            self.assertFalse(conn.closed)
            self.assertFalse(conn.autocommit)

            with conn.cursor() as cur:
                integration.verify_scratch_cursor(cur)

            result = original(*args, **kwargs)

            evidence["original_completed"] += 1

            if verify is not None:
                verify(conn, bound.arguments, result)

            evidence["failure_reached"] += 1

            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 / 0")

            except integration.psycopg2.Error as exc:
                evidence["sqlstate"] = exc.pgcode
                raise

            self.fail("Expected PostgreSQL division-by-zero error")

        original_transaction = db.transaction
        original_get_conn = db.get_conn

        with patch.object(
            target,
            attribute,
            side_effect=wrapped,
        ):
            yield evidence

        self.assertIs(
            getattr(target, attribute),
            original,
        )

        self.assertIs(
            db.transaction,
            original_transaction,
        )

        self.assertIs(
            db.get_conn,
            original_get_conn,
        )

        self.assertEqual(
            evidence,
            {
                "calls": 1,
                "original_completed": 1,
                "failure_reached": 1,
                "sqlstate": "22012",
            },
            "The expected real SQL failure was not reached",
        )

    def test_create_fault_injection_after_labels(self):
        """Verify real SQL failure after article labels are written."""

        from app.handlers import pages

        with self.user_fixture() as fixture:

            def verify(conn, arguments, result):
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT
                            p.id::text,
                            p.current_version,
                            r.version,
                            l.name
                        FROM pages AS p
                        JOIN page_revisions AS r
                            ON r.page_id = p.id
                        JOIN page_labels AS pl
                            ON pl.page_id = p.id
                        JOIN labels AS l
                            ON l.id = pl.label_id
                        WHERE p.space_id = %s
                        AND l.name = %s
                        """,
                        (
                            fixture["space_id"],
                            fixture["label"],
                        ),
                    )

                    rows = cur.fetchall()

                    self.assertEqual(len(rows), 1)

                    page_id, version, revision, label = rows[0]

                    self.assertTrue(page_id)
                    self.assertEqual(version, 1)
                    self.assertEqual(revision, 1)
                    self.assertEqual(label, fixture["label"])

                    cur.execute(
                        """
                        SELECT count(*)
                        FROM audit_log
                        WHERE object_id = %s
                        AND action = 'page.create'
                        """,
                        (page_id,),
                    )

                    self.assertEqual(cur.fetchone()[0], 0)

            before = self.snapshot_article_state(fixture)

            self.assertTrue(
                all(not rows for rows in before.values())
            )

            with self.inject_sql_failure_after(
                pages,
                "_labels",
                verify=verify,
            ) as evidence:

                response = self.assert_security_rejected(
                    fixture,
                    "<p>Fault injection article</p>",
                    {},
                    "500 Internal Server Error",
                    "internal",
                )

                self.assertEqual(
                    response,
                    {"error": "internal"},
                )

            self.assertEqual(
                evidence["sqlstate"],
                "22012",
            )

            self.assertEqual(
                self.snapshot_article_state(fixture),
                before,
            )


    def test_create_rollback_multiple_labels(self):
        """Rollback a new article, revision and multiple labels."""

        from app.handlers import pages

        with self.user_fixture() as fixture:

            labels = [
                fixture["label"],
                fixture["label"] + "_second",
                fixture["label"] + "_third",
            ]

            def label_state():
                return self.fetch_rows(
                    """
                    SELECT to_jsonb(l)
                    FROM labels AS l
                    WHERE name = ANY(%s::text[])
                    ORDER BY name
                    """,
                    (labels,),
                )

            before = self.snapshot_article_state(fixture)
            labels_before = label_state()

            self.assertTrue(
                all(not rows for rows in before.values())
            )

            self.assertEqual(labels_before, [])

            def verify(conn, arguments, result):
                with conn.cursor() as cur:

                    cur.execute(
                        """
                        SELECT id::text, current_version
                        FROM pages
                        WHERE space_id = %s
                        """,
                        (fixture["space_id"],),
                    )

                    rows = cur.fetchall()

                    self.assertEqual(len(rows), 1)

                    page_id, version = rows[0]

                    self.assertEqual(version, 1)

                    cur.execute(
                        """
                        SELECT version
                        FROM page_revisions
                        WHERE page_id = %s
                        """,
                        (page_id,),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [(1,)],
                    )

                    cur.execute(
                        """
                        SELECT l.name
                        FROM page_labels AS pl
                        JOIN labels AS l
                            ON l.id = pl.label_id
                        WHERE pl.page_id = %s
                        ORDER BY l.name
                        """,
                        (page_id,),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [(name,) for name in sorted(labels)],
                    )

                    cur.execute(
                        """
                        SELECT count(*)
                        FROM labels
                        WHERE name = ANY(%s::text[])
                        """,
                        (labels,),
                    )

                    self.assertEqual(cur.fetchone()[0], 3)

            try:

                with self.inject_sql_failure_after(
                    pages,
                    "_labels",
                    verify=verify,
                ):

                    response = self.assert_security_rejected(
                        fixture,
                        "<p>Multiple labels rollback</p>",
                        {},
                        "500 Internal Server Error",
                        "internal",
                        labels=labels,
                    )

                    self.assertEqual(
                        response,
                        {"error": "internal"},
                    )

                self.assertEqual(
                    self.snapshot_article_state(fixture),
                    before,
                )

                self.assertEqual(
                    label_state(),
                    labels_before,
                )

            finally:

                # Remove only test-specific extra labels if a
                # regression unexpectedly leaves committed rows.
                with self.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            DELETE FROM labels
                            WHERE name = ANY(%s::text[])
                            """,
                            (labels[1:],),
                        )

                    conn.commit()

    def test_create_rollback_preserves_existing_article(self):
        """A failed new article must preserve existing shared data."""

        from app.handlers import pages

        with self.user_fixture() as fixture:

            original_html = "<p>Existing committed article</p>"
            original_title = "Existing committed article"

            created = self.call_create(
                fixture,
                title=original_title,
                content=original_html,
            )

            existing_id = created["id"]

            before = self.assert_created_article(
                fixture,
                existing_id,
                original_html,
                title=original_title,
            )

            shared_label_id = before["labels"][0]["id"]

            def verify(conn, arguments, result):
                with conn.cursor() as cur:

                    cur.execute(
                        """
                        SELECT id::text, title, current_version
                        FROM pages
                        WHERE space_id = %s
                        ORDER BY title
                        """,
                        (fixture["space_id"],),
                    )

                    rows = cur.fetchall()

                    self.assertEqual(len(rows), 2)

                    existing = [
                        row for row in rows
                        if row[0] == str(existing_id)
                    ]

                    pending = [
                        row for row in rows
                        if row[0] != str(existing_id)
                    ]

                    self.assertEqual(
                        existing,
                        [(str(existing_id), original_title, 1)],
                    )

                    self.assertEqual(len(pending), 1)

                    pending_id, pending_title, version = pending[0]

                    self.assertEqual(
                        pending_title,
                        "Pending article rollback",
                    )

                    self.assertEqual(version, 1)

                    cur.execute(
                        """
                        SELECT page_id::text, version
                        FROM page_revisions
                        WHERE page_id = ANY(%s::uuid[])
                        ORDER BY page_id
                        """,
                        ([str(existing_id), pending_id],),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [
                            (page_id, 1)
                            for page_id in sorted([
                                str(existing_id),
                                pending_id,
                            ])
                        ],
                    )

                    cur.execute(
                        """
                        SELECT page_id::text, label_id::text
                        FROM page_labels
                        WHERE page_id = ANY(%s::uuid[])
                        ORDER BY page_id
                        """,
                        ([str(existing_id), pending_id],),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [
                            (page_id, str(shared_label_id))
                            for page_id in sorted([
                                str(existing_id),
                                pending_id,
                            ])
                        ],
                    )

                    cur.execute(
                        """
                        SELECT count(*)
                        FROM labels
                        WHERE name = %s
                        """,
                        (fixture["label"],),
                    )

                    self.assertEqual(cur.fetchone()[0], 1)

                    cur.execute(
                        """
                        SELECT count(*)
                        FROM audit_log
                        WHERE object_id = %s
                        AND action = 'page.create'
                        """,
                        (pending_id,),
                    )

                    self.assertEqual(cur.fetchone()[0], 0)

            with self.inject_sql_failure_after(
                pages,
                "_labels",
                verify=verify,
            ):

                response = self.assert_security_rejected(
                    fixture,
                    "<p>Pending article</p>",
                    {},
                    "500 Internal Server Error",
                    "internal",
                    title="Pending article rollback",
                )

                self.assertEqual(
                    response,
                    {"error": "internal"},
                )

            after = self.assert_created_article(
                fixture,
                existing_id,
                original_html,
                title=original_title,
            )

            self.assertEqual(after, before)


    def assert_pdf_binding_rollback(
        self,
        fixture,
        *,
        imports=(),
        pdfs=(),
    ):
        """Verify real PDF binding followed by automatic rollback."""

        from app import pdf_import_binding

        imports = tuple(imports)
        pdfs = tuple(pdfs)

        self.assertTrue(imports or pdfs)

        all_pdf_ids = [
            material["pdf_id"]
            for material in imports + pdfs
        ]

        self.assertEqual(
            len(all_pdf_ids),
            len(set(all_pdf_ids)),
        )

        html = "<p>PDF binding rollback article</p>" + "".join(
            material["html"]
            for material in imports + pdfs
        )

        revisions = {
            material["import_id"]: material["revision"]
            for material in imports
        }

        self.assertEqual(len(revisions), len(imports))

        before_article = self.snapshot_article_state(fixture)

        self.assertTrue(
            all(not rows for rows in before_article.values())
        )

        before_imports = {}

        before_images = {}

        before_pdfs = {}

        for material in imports:

            import_id = material["import_id"]

            self.assert_import_ready(material)

            before_imports[import_id] = (
                self.snapshot_import(material)
            )

            before_images[import_id] = (
                self.snapshot_images(material)
            )

        for material in pdfs:

            self.assert_pdf_bound(material, None)

            before_pdfs[material["pdf_id"]] = (
                self.snapshot_pdf(material)
            )

        def verify(conn, arguments, result):

            page_id = str(arguments["page_id"])

            self.assertEqual(
                str(arguments["space_id"]),
                str(fixture["space_id"]),
            )

            self.assertEqual(
                set(result),
                set(revisions),
            )

            with conn.cursor() as cur:

                cur.execute(
                    """
                    SELECT
                        id::text,
                        current_version,
                        created_by::text
                    FROM pages
                    WHERE space_id = %s
                    """,
                    (fixture["space_id"],),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [
                        (
                            page_id,
                            1,
                            str(fixture["user_id"]),
                        )
                    ],
                )

                cur.execute(
                    """
                    SELECT count(*)
                    FROM page_revisions
                    WHERE page_id = %s
                    AND version = 1
                    """,
                    (page_id,),
                )

                self.assertEqual(cur.fetchone()[0], 1)

                cur.execute(
                    """
                    SELECT id::text, page_id::text
                    FROM pdf_uploads
                    WHERE id = ANY(%s::uuid[])
                    ORDER BY id
                    """,
                    (all_pdf_ids,),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [
                        (pdf_id, page_id)
                        for pdf_id in sorted(all_pdf_ids)
                    ],
                )

                for material in imports:

                    import_id = material["import_id"]

                    cur.execute(
                        """
                        SELECT
                            to_jsonb(i),
                            to_jsonb(p)
                        FROM pdf_imports AS i
                        JOIN pdf_uploads AS p
                            ON p.id = i.pdf_id
                        WHERE i.id = %s
                        """,
                        (import_id,),
                    )

                    rows = cur.fetchall()

                    self.assertEqual(len(rows), 1)

                    imported, pdf = rows[0]

                    expected_import = dict(
                        before_imports[import_id]["import"]
                    )

                    expected_import["status"] = "saved"

                    expected_import["revision"] = (
                        material["revision"] + 1
                    )

                    expected_import["updated_at"] = (
                        imported["updated_at"]
                    )

                    expected_pdf = dict(
                        before_imports[import_id]["pdf"]
                    )

                    expected_pdf["page_id"] = page_id

                    self.assertEqual(
                        imported,
                        expected_import,
                    )

                    self.assertEqual(
                        pdf,
                        expected_pdf,
                    )

                    cur.execute(
                        """
                        SELECT to_jsonb(img)
                        FROM pdf_import_images AS img
                        WHERE img.import_id = %s
                        ORDER BY img.id
                        """,
                        (import_id,),
                    )

                    self.assertEqual(
                        [row[0] for row in cur.fetchall()],
                        before_images[import_id],
                    )

                for material in pdfs:

                    pdf_id = material["pdf_id"]

                    cur.execute(
                        """
                        SELECT to_jsonb(p)
                        FROM pdf_uploads AS p
                        WHERE p.id = %s
                        """,
                        (pdf_id,),
                    )

                    rows = cur.fetchall()

                    self.assertEqual(len(rows), 1)

                    expected_pdf = dict(
                        before_pdfs[pdf_id]
                    )

                    expected_pdf["page_id"] = page_id

                    self.assertEqual(
                        rows[0][0],
                        expected_pdf,
                    )

                cur.execute(
                    """
                    SELECT count(*)
                    FROM audit_log
                    WHERE object_id = %s
                    AND action = 'page.create'
                    """,
                    (page_id,),
                )

                self.assertEqual(cur.fetchone()[0], 0)

        with self.inject_sql_failure_after(
            pdf_import_binding,
            "bind_page_imports",
            verify=verify,
        ) as evidence:

            response = self.assert_security_rejected(
                fixture,
                html,
                revisions,
                "500 Internal Server Error",
                "internal",
                imports=imports,
                pdfs=pdfs,
            )

            self.assertEqual(
                response,
                {"error": "internal"},
            )

        self.assertEqual(
            evidence["sqlstate"],
            "22012",
        )

        self.assertEqual(
            self.snapshot_article_state(fixture),
            before_article,
        )

        for material in imports:

            import_id = material["import_id"]

            self.assert_import_ready(material)

            self.assertEqual(
                self.snapshot_import(material),
                before_imports[import_id],
            )

            self.assertEqual(
                self.snapshot_images(material),
                before_images[import_id],
            )

        for material in pdfs:

            self.assert_pdf_bound(material, None)

            self.assertEqual(
                self.snapshot_pdf(material),
                before_pdfs[material["pdf_id"]],
            )

    def test_create_rollback_ordinary_pdf_binding(self):
        """Rollback a real ordinary PDF attachment binding."""

        with self.user_fixture() as fixture:

            pdf = self.create_pdf(fixture)

            self.assert_pdf_binding_rollback(
                fixture,
                pdfs=(pdf,),
            )

    def test_create_rollback_single_pdf_import(self):
        """Restore a saved import to its original ready state."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            self.assert_pdf_binding_rollback(
                fixture,
                imports=(material,),
            )

    def test_create_rollback_pdf_import_with_images(self):
        """Rollback PDF binding without changing image metadata."""

        with self.user_fixture() as fixture:

            material = self.create_pdf_import(fixture)

            for _ in range(3):

                material = self.create_pdf_image(
                    fixture,
                    material,
                )

            self.assertEqual(
                len(self.snapshot_images(material)),
                3,
            )

            self.assert_pdf_binding_rollback(
                fixture,
                imports=(material,),
            )

    def test_create_rollback_multiple_pdf_imports(self):
        """Rollback several imports and an ordinary PDF together."""

        with self.user_fixture() as fixture:

            materials = []

            for image_count in (1, 2, 3):

                material = self.create_pdf_import(fixture)

                for _ in range(image_count):

                    material = self.create_pdf_image(
                        fixture,
                        material,
                    )

                self.assertEqual(
                    len(self.snapshot_images(material)),
                    image_count,
                )

                materials.append(material)

            materials.sort(
                key=lambda item: item["import_id"],
                reverse=True,
            )

            pdf = self.create_pdf(fixture)

            self.assert_pdf_binding_rollback(
                fixture,
                imports=materials,
                pdfs=(pdf,),
            )


    def assert_video_rollback_on_pdf_rejection(
        self,
        fixture,
        material,
        video,
        revisions,
        expected_status,
        expected_error,
    ):
        """Verify real video binding before PDF validation fails."""

        import inspect
        from unittest.mock import patch

        from app import pdf_import_binding

        original = pdf_import_binding.bind_page_imports
        signature = inspect.signature(original)

        before_article = self.snapshot_article_state(fixture)
        before_import = self.assert_import_ready(material)
        before_images = self.snapshot_images(material)
        before_video = self.assert_video_bound(video, None)

        evidence = {
            "calls": 0,
            "video_bound": 0,
        }

        def observed_binding(*args, **kwargs):

            evidence["calls"] += 1

            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()

            conn = bound.arguments["conn"]
            page_id = str(bound.arguments["page_id"])

            self.assertIsNotNone(conn)
            self.assertFalse(conn.closed)
            self.assertFalse(conn.autocommit)

            with conn.cursor() as cur:

                integration.verify_scratch_cursor(cur)

                cur.execute(
                    """
                    SELECT to_jsonb(v)
                    FROM video_uploads AS v
                    WHERE v.id = %s
                    """,
                    (video["video_id"],),
                )

                rows = cur.fetchall()

                self.assertEqual(len(rows), 1)

                expected_video = dict(before_video)
                expected_video["page_id"] = page_id

                self.assertEqual(
                    rows[0][0],
                    expected_video,
                )

                cur.execute(
                    """
                    SELECT count(*)
                    FROM pages
                    WHERE id = %s
                    AND space_id = %s
                    """,
                    (page_id, fixture["space_id"]),
                )

                self.assertEqual(cur.fetchone()[0], 1)

            evidence["video_bound"] += 1

            return original(*args, **kwargs)

        html = (
            "<p>Video and PDF rollback</p>"
            + video["html"]
            + material["html"]
        )

        with patch.object(
            pdf_import_binding,
            "bind_page_imports",
            side_effect=observed_binding,
        ):

            self.assert_security_rejected(
                fixture,
                html,
                revisions,
                expected_status,
                expected_error,
                imports=(material,),
                videos=(video,),
            )

        self.assertIs(
            pdf_import_binding.bind_page_imports,
            original,
        )

        self.assertEqual(
            evidence,
            {
                "calls": 1,
                "video_bound": 1,
            },
        )

        self.assertEqual(
            self.snapshot_article_state(fixture),
            before_article,
        )

        self.assertEqual(
            self.snapshot_import(material),
            before_import,
        )

        self.assertEqual(
            self.snapshot_images(material),
            before_images,
        )

        self.assertEqual(
            self.snapshot_video(video),
            before_video,
        )

        self.assert_import_ready(material)
        self.assert_video_bound(video, None)

    def test_create_rollback_video_on_stale_pdf_revision(self):
        """Rollback video when PDF revision validation returns 409."""

        with self.user_fixture() as fixture:

            video = self.create_video(fixture)

            material = self.create_pdf_import(fixture)

            material = self.create_pdf_image(
                fixture,
                material,
            )

            self.assert_video_rollback_on_pdf_rejection(
                fixture,
                material,
                video,
                {
                    material["import_id"]:
                        material["revision"] - 1,
                },
                "409 Conflict",
                "PDF import has changed or is unavailable",
            )

    def test_create_rollback_video_on_missing_pdf_revision(self):
        """Rollback video when required PDF revision is absent."""

        with self.user_fixture() as fixture:

            video = self.create_video(fixture)

            material = self.create_pdf_import(fixture)

            self.assert_video_rollback_on_pdf_rejection(
                fixture,
                material,
                video,
                {},
                "409 Conflict",
                "PDF import has changed or is unavailable",
            )

    def test_create_rollback_video_and_pdf_after_binding(self):
        """Rollback all media after successful real bindings."""

        from app import pdf_import_binding

        with self.user_fixture() as fixture:

            videos = [
                self.create_video(fixture)
                for _ in range(2)
            ]

            material = self.create_pdf_import(fixture)

            for _ in range(2):

                material = self.create_pdf_image(
                    fixture,
                    material,
                )

            pdf = self.create_pdf(fixture)

            before_article = self.snapshot_article_state(fixture)
            before_import = self.assert_import_ready(material)
            before_images = self.snapshot_images(material)
            before_pdf = self.assert_pdf_bound(pdf, None)

            before_videos = {
                video["video_id"]:
                    self.assert_video_bound(video, None)
                for video in videos
            }

            html = (
                "<p>Combined media rollback</p>"
                + "".join(
                    video["html"]
                    for video in videos
                )
                + material["html"]
                + pdf["html"]
            )

            revisions = {
                material["import_id"]: material["revision"],
            }

            def verify(conn, arguments, result):

                page_id = str(arguments["page_id"])

                self.assertEqual(
                    set(result),
                    {material["import_id"]},
                )

                with conn.cursor() as cur:

                    cur.execute(
                        """
                        SELECT to_jsonb(v)
                        FROM video_uploads AS v
                        WHERE v.id = ANY(%s::uuid[])
                        ORDER BY v.id
                        """,
                        (list(before_videos),),
                    )

                    actual_videos = [
                        row[0]
                        for row in cur.fetchall()
                    ]

                    expected_videos = []

                    for video_id in sorted(before_videos):

                        expected = dict(
                            before_videos[video_id]
                        )

                        expected["page_id"] = page_id

                        expected_videos.append(expected)

                    self.assertEqual(
                        actual_videos,
                        expected_videos,
                    )

                    cur.execute(
                        """
                        SELECT id::text, page_id::text
                        FROM pdf_uploads
                        WHERE id = ANY(%s::uuid[])
                        ORDER BY id
                        """,
                        ([
                            material["pdf_id"],
                            pdf["pdf_id"],
                        ],),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [
                            (pdf_id, page_id)
                            for pdf_id in sorted([
                                material["pdf_id"],
                                pdf["pdf_id"],
                            ])
                        ],
                    )

                    cur.execute(
                        """
                        SELECT status, revision
                        FROM pdf_imports
                        WHERE id = %s
                        """,
                        (material["import_id"],),
                    )

                    self.assertEqual(
                        cur.fetchall(),
                        [
                            (
                                "saved",
                                material["revision"] + 1,
                            )
                        ],
                    )

                    cur.execute(
                        """
                        SELECT to_jsonb(img)
                        FROM pdf_import_images AS img
                        WHERE import_id = %s
                        ORDER BY id
                        """,
                        (material["import_id"],),
                    )

                    self.assertEqual(
                        [row[0] for row in cur.fetchall()],
                        before_images,
                    )

            with self.inject_sql_failure_after(
                pdf_import_binding,
                "bind_page_imports",
                verify=verify,
            ):

                response = self.assert_security_rejected(
                    fixture,
                    html,
                    revisions,
                    "500 Internal Server Error",
                    "internal",
                    imports=(material,),
                    pdfs=(pdf,),
                    videos=videos,
                )

                self.assertEqual(
                    response,
                    {"error": "internal"},
                )

            self.assertEqual(
                self.snapshot_article_state(fixture),
                before_article,
            )

            self.assertEqual(
                self.snapshot_import(material),
                before_import,
            )

            self.assertEqual(
                self.snapshot_images(material),
                before_images,
            )

            self.assertEqual(
                self.snapshot_pdf(pdf),
                before_pdf,
            )

            self.assert_import_ready(material)
            self.assert_pdf_bound(pdf, None)

            for video in videos:

                self.assertEqual(
                    self.snapshot_video(video),
                    before_videos[video["video_id"]],
                )

                self.assert_video_bound(video, None)


    def assert_audit_failure_rollback(
        self,
        fixture,
        *,
        retry=False,
    ):
        """Rollback a real audit insert and optionally retry."""

        from app import audit

        material = self.create_pdf_import(fixture)

        for _ in range(2):
            material = self.create_pdf_image(
                fixture,
                material,
            )

        pdf = self.create_pdf(fixture)
        video = self.create_video(fixture)

        html = (
            "<p>Audit rollback and retry article</p>"
            + material["html"]
            + pdf["html"]
            + video["html"]
        )

        revisions = {
            material["import_id"]: material["revision"],
        }

        before_article = self.snapshot_article_state(fixture)
        before_import = self.assert_import_ready(material)
        before_images = self.snapshot_images(material)
        before_pdf = self.assert_pdf_bound(pdf, None)
        before_video = self.assert_video_bound(video, None)

        self.assertEqual(len(before_images), 2)

        self.assertTrue(
            all(not rows for rows in before_article.values())
        )

        observed = {
            "page_id": None,
            "audit_verified": False,
        }

        def verify(conn, arguments, result):

            self.assertEqual(
                arguments["action"],
                "page.create",
            )

            page_id = str(arguments["entity_id"])

            observed["page_id"] = page_id

            with conn.cursor() as cur:

                cur.execute(
                    """
                    SELECT
                        id::text,
                        current_version,
                        created_by::text
                    FROM pages
                    WHERE space_id = %s
                    """,
                    (fixture["space_id"],),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [
                        (
                            page_id,
                            1,
                            str(fixture["user_id"]),
                        )
                    ],
                )

                cur.execute(
                    """
                    SELECT version
                    FROM page_revisions
                    WHERE page_id = %s
                    """,
                    (page_id,),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [(1,)],
                )

                cur.execute(
                    """
                    SELECT l.name
                    FROM page_labels AS pl
                    JOIN labels AS l
                        ON l.id = pl.label_id
                    WHERE pl.page_id = %s
                    """,
                    (page_id,),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [(fixture["label"],)],
                )

                cur.execute(
                    """
                    SELECT id::text, page_id::text
                    FROM pdf_uploads
                    WHERE id = ANY(%s::uuid[])
                    ORDER BY id
                    """,
                    ([
                        material["pdf_id"],
                        pdf["pdf_id"],
                    ],),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [
                        (pdf_id, page_id)
                        for pdf_id in sorted([
                            material["pdf_id"],
                            pdf["pdf_id"],
                        ])
                    ],
                )

                cur.execute(
                    """
                    SELECT status, revision
                    FROM pdf_imports
                    WHERE id = %s
                    """,
                    (material["import_id"],),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [
                        (
                            "saved",
                            material["revision"] + 1,
                        )
                    ],
                )

                cur.execute(
                    """
                    SELECT to_jsonb(img)
                    FROM pdf_import_images AS img
                    WHERE img.import_id = %s
                    ORDER BY img.id
                    """,
                    (material["import_id"],),
                )

                self.assertEqual(
                    [row[0] for row in cur.fetchall()],
                    before_images,
                )

                cur.execute(
                    """
                    SELECT to_jsonb(v)
                    FROM video_uploads AS v
                    WHERE v.id = %s
                    """,
                    (video["video_id"],),
                )

                expected_video = dict(before_video)
                expected_video["page_id"] = page_id

                self.assertEqual(
                    cur.fetchall(),
                    [(expected_video,)],
                )

                cur.execute(
                    """
                    SELECT
                        actor_id::text,
                        action,
                        object_type,
                        object_id::text,
                        event_data
                    FROM audit_log
                    WHERE object_id = %s
                    AND action = 'page.create'
                    """,
                    (page_id,),
                )

                self.assertEqual(
                    cur.fetchall(),
                    [
                        (
                            str(fixture["user_id"]),
                            "page.create",
                            "page",
                            page_id,
                            {},
                        )
                    ],
                )

            observed["audit_verified"] = True

        original_audit = audit.log

        with self.inject_sql_failure_after(
            audit,
            "log",
            verify=verify,
        ) as evidence:

            response = self.assert_security_rejected(
                fixture,
                html,
                revisions,
                "500 Internal Server Error",
                "internal",
                imports=(material,),
                pdfs=(pdf,),
                videos=(video,),
            )

            self.assertEqual(
                response,
                {"error": "internal"},
            )

        self.assertIs(audit.log, original_audit)

        self.assertEqual(
            evidence["sqlstate"],
            "22012",
        )

        self.assertTrue(observed["audit_verified"])
        self.assertIsNotNone(observed["page_id"])

        failed_page_id = observed["page_id"]

        self.assertEqual(
            self.snapshot_article_state(fixture),
            before_article,
        )

        self.assertEqual(
            self.snapshot_import(material),
            before_import,
        )

        self.assertEqual(
            self.snapshot_images(material),
            before_images,
        )

        self.assertEqual(
            self.snapshot_pdf(pdf),
            before_pdf,
        )

        self.assertEqual(
            self.snapshot_video(video),
            before_video,
        )

        self.assert_import_ready(material)
        self.assert_pdf_bound(pdf, None)
        self.assert_video_bound(video, None)

        self.assertEqual(
            self.fetch_rows(
                """
                SELECT id
                FROM pages
                WHERE id = %s
                """,
                (failed_page_id,),
            ),
            [],
        )

        self.assertEqual(
            self.fetch_rows(
                """
                SELECT id
                FROM audit_log
                WHERE object_id = %s
                AND action = 'page.create'
                """,
                (failed_page_id,),
            ),
            [],
        )

        if not retry:
            return

        # Retry with exactly the same materials and revision map.
        # No replacement uploads or new import are created.
        created = self.call_create(
            fixture,
            content=html,
            pdf_import_revisions=revisions,
        )

        page_id = created["id"]

        self.assertNotEqual(
            str(page_id),
            failed_page_id,
        )

        state = self.assert_created_article(
            fixture,
            page_id,
            html,
        )

        self.assert_import_metadata_transition(
            material,
            before_import,
            page_id,
        )

        self.assertEqual(
            self.snapshot_images(material),
            before_images,
        )

        expected_pdf = dict(before_pdf)
        expected_pdf["page_id"] = str(page_id)

        self.assertEqual(
            self.assert_pdf_bound(pdf, page_id),
            expected_pdf,
        )

        expected_video = dict(before_video)
        expected_video["page_id"] = str(page_id)

        self.assertEqual(
            self.assert_video_bound(video, page_id),
            expected_video,
        )

        self.assert_saved_article_references(
            state,
            {
                material["pdf_id"],
                pdf["pdf_id"],
            },
            {
                str(image["id"])
                for image in before_images
            },
        )

        for key in (
            "pages",
            "revisions",
            "labels",
            "page_labels",
            "audit",
        ):
            self.assertEqual(len(state[key]), 1)

        self.assertEqual(
            self.fetch_rows(
                """
                SELECT id
                FROM audit_log
                WHERE object_id = %s
                AND action = 'page.create'
                """,
                (failed_page_id,),
            ),
            [],
        )

    def test_create_rollback_after_audit_insert(self):
        """Rollback article, media and an already inserted audit."""

        with self.user_fixture() as fixture:

            self.assert_audit_failure_rollback(
                fixture,
            )

    def test_create_retry_after_audit_failure(self):
        """Retry the same import after rollback without duplicates."""

        with self.user_fixture() as fixture:

            self.assert_audit_failure_rollback(
                fixture,
                retry=True,
            )


    def assert_no_article_materials(self, fixture):
        """Verify that an HTML-only article creates no media."""

        for table in ("pdf_uploads", "video_uploads"):
            rows = self.fetch_rows(
                f"SELECT id FROM {table} WHERE uploaded_by = %s",
                (fixture["user_id"],),
            )
            self.assertEqual(rows, [], table)

        rows = self.fetch_rows(
            """
            SELECT id
            FROM pdf_imports
            WHERE space_id = %s
            """,
            (fixture["space_id"],),
        )
        self.assertEqual(rows, [])

        rows = self.fetch_rows(
            """
            SELECT img.id
            FROM pdf_import_images AS img
            JOIN pdf_imports AS i
                ON i.id = img.import_id
            WHERE i.space_id = %s
            """,
            (fixture["space_id"],),
        )
        self.assertEqual(rows, [])


    def test_create_empty_article_without_materials(self):
        """Save an empty draft without creating media metadata."""

        from app.video_links import extract_video_ids

        with self.user_fixture() as fixture:

            result = self.call_create(
                fixture,
                content="",
            )

            self.assertEqual(set(result), {"id", "current_version"})
            self.assertEqual(result["current_version"], 1)

            state = self.assert_created_article(
                fixture,
                result["id"],
                "",
            )

            html = self.assert_saved_article_references(
                state,
                set(),
                set(),
            )

            self.assertEqual(html, "")
            self.assertEqual(extract_video_ids(html), set())

            self.assert_no_article_materials(fixture)


    def test_create_structured_html_without_materials(self):
        """Preserve semantic HTML and Cyrillic text in PostgreSQL."""

        from app.video_links import extract_video_ids

        html = (
            "<h1>Руководство пользователя</h1>"
            "<h2>Порядок работы</h2>"
            "<p><strong>Важно:</strong> "
            "<em>проверьте данные</em> "
            "<u>перед сохранением</u>.</p>"
            '<ol type="a" start="3">'
            "<li>Первый шаг</li>"
            '<li value="5">Второй шаг</li>'
            "</ol>"
            '<ul class="original-markers">'
            '<li><span class="list-marker">—</span> '
            "Примечание</li>"
            "</ul>"
            "<blockquote>Дополнительная информация</blockquote>"
            '<pre><code data-lang="python">'
            "print(1)</code></pre>"
            "<table><thead><tr>"
            '<th scope="col" colspan="2">Параметры</th>'
            "</tr></thead><tbody>"
            '<tr><td rowspan="2">Раздел</td>'
            "<td>Значение 1</td></tr>"
            "<tr><td>Значение 2</td></tr>"
            "</tbody></table>"
            '<p><a href="https://example.invalid/help" '
            'title="Справка">Документация</a></p>'
        )

        title = "Проверка структуры статьи"

        with self.user_fixture() as fixture:

            result = self.call_create(
                fixture,
                title=title,
                content=html,
                pdf_import_revisions={},
            )

            state = self.assert_created_article(
                fixture,
                result["id"],
                html,
                title=title,
            )

            stored_html = self.assert_saved_article_references(
                state,
                set(),
                set(),
            )

            self.assertEqual(stored_html, html)

            self.assertEqual(
                extract_video_ids(stored_html),
                set(),
            )

            self.assert_no_article_materials(fixture)


    def test_create_sanitized_html_without_materials(self):
        """Persist only allowed HTML and safe attributes."""

        from app.video_links import extract_video_ids

        raw_html = (
            '<h2 onclick="unsafe()">Заголовок</h2>'
            '<p style="color:red" id="unsafe">'
            "Безопасный текст</p>"
            '<p><a href="javascript:unsafe()" '
            'onclick="unsafe()">Ссылка</a></p>'
            "<script>unsafe()</script>"
            '<div data-pdf-id="invalid">Примечание</div>'
        )

        expected_html = (
            "<h2>Заголовок</h2>"
            "<p>Безопасный текст</p>"
            "<p><a>Ссылка</a></p>"
            "unsafe()"
            "<div>Примечание</div>"
        )

        with self.user_fixture() as fixture:

            result = self.call_create(
                fixture,
                content=raw_html,
            )

            state = self.assert_created_article(
                fixture,
                result["id"],
                raw_html,
            )

            stored_html = self.assert_saved_article_references(
                state,
                set(),
                set(),
            )

            self.assertEqual(
                stored_html,
                expected_html,
            )

            for forbidden in (
                "<script",
                "onclick=",
                "style=",
                "javascript:",
                "data-pdf-id=",
                'id="unsafe"',
            ):
                self.assertNotIn(forbidden, stored_html)

            self.assertEqual(
                extract_video_ids(stored_html),
                set(),
            )

            self.assert_no_article_materials(fixture)


    def assert_legacy_media_save(
        self,
        fixture,
        *,
        pdfs=(),
        videos=(),
    ):
        """Verify successful legacy media binding without imports."""

        from app.video_links import extract_video_ids

        pdfs = tuple(pdfs)
        videos = tuple(videos)

        pdf_ids = {
            material["pdf_id"]
            for material in pdfs
        }

        video_ids = {
            material["video_id"]
            for material in videos
        }

        self.assertEqual(len(pdf_ids), len(pdfs))
        self.assertEqual(len(video_ids), len(videos))

        before_pdfs = {
            material["pdf_id"]:
                self.assert_pdf_bound(material, None)
            for material in pdfs
        }

        before_videos = {
            material["video_id"]:
                self.assert_video_bound(material, None)
            for material in videos
        }

        html = (
            "<h2>Обычные вложения</h2>"
            "<p>Документы и видеоматериалы.</p>"
            + "".join(
                material["html"]
                for material in pdfs
            )
            + "".join(
                material["html"]
                for material in videos
            )
        )

        # Legacy clients do not send pdf_import_revisions.
        result = self.call_create(
            fixture,
            content=html,
        )

        self.assertEqual(set(result), {"id", "current_version"})
        self.assertEqual(result["current_version"], 1)

        page_id = result["id"]

        state = self.assert_created_article(
            fixture,
            page_id,
            html,
        )

        stored_html = self.assert_saved_article_references(
            state,
            pdf_ids,
            set(),
        )

        self.assertEqual(
            extract_video_ids(stored_html),
            video_ids,
        )

        for material in pdfs:

            after = self.assert_pdf_bound(
                material,
                page_id,
            )

            self.assertEqual(
                after,
                {
                    **before_pdfs[material["pdf_id"]],
                    "page_id": str(page_id),
                },
            )

        for material in videos:

            after = self.assert_video_bound(
                material,
                page_id,
            )

            self.assertEqual(
                after,
                {
                    **before_videos[material["video_id"]],
                    "page_id": str(page_id),
                },
            )

        for table, expected_ids in (
            ("pdf_uploads", pdf_ids),
            ("video_uploads", video_ids),
        ):

            rows = self.fetch_rows(
                f"""
                SELECT id::text, page_id::text
                FROM {table}
                WHERE uploaded_by = %s
                ORDER BY id
                """,
                (fixture["user_id"],),
            )

            self.assertEqual(
                rows,
                [
                    (material_id, str(page_id))
                    for material_id in sorted(expected_ids)
                ],
            )

        imports = self.fetch_rows(
            """
            SELECT i.id
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE i.space_id = %s
               OR p.uploaded_by = %s
            """,
            (
                fixture["space_id"],
                fixture["user_id"],
            ),
        )

        self.assertEqual(imports, [])

        images = self.fetch_rows(
            """
            SELECT img.id
            FROM pdf_import_images AS img
            JOIN pdf_imports AS i
                ON i.id = img.import_id
            WHERE i.space_id = %s
            """,
            (fixture["space_id"],),
        )

        self.assertEqual(images, [])

        return state


    def test_create_article_with_ordinary_video(self):
        """Save an ordinary video without a PDF import."""

        with self.user_fixture() as fixture:

            video = self.create_video(fixture)

            self.assert_legacy_media_save(
                fixture,
                videos=(video,),
            )


    def test_create_article_with_multiple_ordinary_videos(self):
        """Bind three independent ordinary videos."""

        with self.user_fixture() as fixture:

            videos = [
                self.create_video(fixture)
                for _ in range(3)
            ]

            videos.sort(
                key=lambda item: item["video_id"],
                reverse=True,
            )

            self.assert_legacy_media_save(
                fixture,
                videos=videos,
            )


    def test_create_article_with_multiple_ordinary_pdfs(self):
        """Bind three ordinary PDFs without import revisions."""

        with self.user_fixture() as fixture:

            pdfs = [
                self.create_pdf(fixture)
                for _ in range(3)
            ]

            pdfs.sort(
                key=lambda item: item["pdf_id"],
                reverse=True,
            )

            self.assert_legacy_media_save(
                fixture,
                pdfs=pdfs,
            )


    def test_create_article_with_ordinary_pdfs_and_videos(self):
        """Save ordinary PDFs and videos in one transaction."""

        with self.user_fixture() as fixture:

            pdfs = [
                self.create_pdf(fixture)
                for _ in range(2)
            ]

            videos = [
                self.create_video(fixture)
                for _ in range(2)
            ]

            self.assert_legacy_media_save(
                fixture,
                pdfs=pdfs,
                videos=videos,
            )


    def assert_mixed_media_save(
        self,
        fixture,
        *,
        imports,
        pdfs=(),
        videos=(),
    ):
        """Save imported and ordinary media in one real transaction."""

        from app.video_links import extract_video_ids

        imports = tuple(imports)
        pdfs = tuple(pdfs)
        videos = tuple(videos)

        self.assertTrue(imports)

        import_ids = {
            material["import_id"]
            for material in imports
        }

        pdf_ids = {
            material["pdf_id"]
            for material in imports + pdfs
        }

        video_ids = {
            material["video_id"]
            for material in videos
        }

        self.assertEqual(
            len(import_ids),
            len(imports),
        )

        self.assertEqual(
            len(pdf_ids),
            len(imports) + len(pdfs),
        )

        self.assertEqual(
            len(video_ids),
            len(videos),
        )

        before_imports = {
            material["import_id"]:
                self.assert_import_ready(material)
            for material in imports
        }

        before_images = {
            material["import_id"]:
                self.snapshot_images(material)
            for material in imports
        }

        before_pdfs = {
            material["pdf_id"]:
                self.assert_pdf_bound(material, None)
            for material in pdfs
        }

        before_videos = {
            material["video_id"]:
                self.assert_video_bound(material, None)
            for material in videos
        }

        image_ids = {
            str(image["id"])
            for images in before_images.values()
            for image in images
        }

        revisions = {
            material["import_id"]: material["revision"]
            for material in imports
        }

        html_parts = [
            "<h1>Объединённая статья</h1>",
            "<p>Импортированные и обычные материалы.</p>",
        ]

        # Interleave imported documents and ordinary attachments.
        count = max(
            len(imports),
            len(pdfs),
            len(videos),
        )

        for index in range(count):

            if index < len(imports):
                html_parts.append(imports[index]["html"])

            if index < len(videos):
                html_parts.append(videos[index]["html"])

            if index < len(pdfs):
                html_parts.append(pdfs[index]["html"])

        html_parts.append(
            "<p>Дополнительное описание пользователя.</p>"
        )

        html = "".join(html_parts)

        result = self.call_create(
            fixture,
            content=html,
            pdf_import_revisions=revisions,
        )

        self.assertEqual(set(result), {"id", "current_version"})
        self.assertEqual(result["current_version"], 1)

        page_id = result["id"]

        state = self.assert_created_article(
            fixture,
            page_id,
            html,
        )

        stored_html = self.assert_saved_article_references(
            state,
            pdf_ids,
            image_ids,
        )

        self.assertEqual(
            extract_video_ids(stored_html),
            video_ids,
        )

        self.assertIn(
            "<h1>Объединённая статья</h1>",
            stored_html,
        )

        self.assertIn(
            "<p>Дополнительное описание пользователя.</p>",
            stored_html,
        )

        for material in imports:

            import_id = material["import_id"]

            self.assert_import_metadata_transition(
                material,
                before_imports[import_id],
                page_id,
            )

            self.assertEqual(
                self.snapshot_images(material),
                before_images[import_id],
            )

        for material in pdfs:

            expected = dict(
                before_pdfs[material["pdf_id"]]
            )

            expected["page_id"] = str(page_id)

            self.assertEqual(
                self.assert_pdf_bound(material, page_id),
                expected,
            )

        for material in videos:

            expected = dict(
                before_videos[material["video_id"]]
            )

            expected["page_id"] = str(page_id)

            self.assertEqual(
                self.assert_video_bound(material, page_id),
                expected,
            )

        for table, expected_ids in (
            ("pdf_uploads", pdf_ids),
            ("video_uploads", video_ids),
        ):

            rows = self.fetch_rows(
                f"""
                SELECT id::text, page_id::text
                FROM {table}
                WHERE uploaded_by = %s
                ORDER BY id
                """,
                (fixture["user_id"],),
            )

            self.assertEqual(
                rows,
                [
                    (material_id, str(page_id))
                    for material_id in sorted(expected_ids)
                ],
            )

        rows = self.fetch_rows(
            """
            SELECT
                i.id::text,
                i.status,
                i.revision,
                p.page_id::text
            FROM pdf_imports AS i
            JOIN pdf_uploads AS p
                ON p.id = i.pdf_id
            WHERE i.space_id = %s
            ORDER BY i.id
            """,
            (fixture["space_id"],),
        )

        self.assertEqual(
            rows,
            [
                (
                    import_id,
                    "saved",
                    revisions[import_id] + 1,
                    str(page_id),
                )
                for import_id in sorted(import_ids)
            ],
        )

        rows = self.fetch_rows(
            """
            SELECT
                img.id::text,
                img.import_id::text
            FROM pdf_import_images AS img
            JOIN pdf_imports AS i
                ON i.id = img.import_id
            WHERE i.space_id = %s
            ORDER BY img.id
            """,
            (fixture["space_id"],),
        )

        expected_images = sorted(
            (
                str(image["id"]),
                import_id,
            )
            for import_id, images in before_images.items()
            for image in images
        )

        self.assertEqual(
            rows,
            expected_images,
        )

        return state


    def create_import_with_images(
        self,
        fixture,
        image_count,
    ):
        """Create a ready import with registered image metadata."""

        self.assertGreaterEqual(image_count, 0)

        material = self.create_pdf_import(fixture)

        for _ in range(image_count):

            material = self.create_pdf_image(
                fixture,
                material,
            )

        self.assertEqual(
            len(self.snapshot_images(material)),
            image_count,
        )

        return material


    def test_create_article_with_import_and_ordinary_pdf(self):
        """Save imported content alongside an ordinary PDF."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                2,
            )

            pdf = self.create_pdf(fixture)

            self.assert_mixed_media_save(
                fixture,
                imports=(material,),
                pdfs=(pdf,),
            )


    def test_create_article_with_import_and_ordinary_video(self):
        """Save imported content alongside an ordinary video."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                2,
            )

            video = self.create_video(fixture)

            self.assert_mixed_media_save(
                fixture,
                imports=(material,),
                videos=(video,),
            )


    def test_create_article_with_all_media_types(self):
        """Save an import, images, ordinary PDFs and videos."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                3,
            )

            pdfs = [
                self.create_pdf(fixture)
                for _ in range(2)
            ]

            videos = [
                self.create_video(fixture)
                for _ in range(2)
            ]

            self.assert_mixed_media_save(
                fixture,
                imports=(material,),
                pdfs=pdfs,
                videos=videos,
            )


    def test_create_article_with_multiple_mixed_imports(self):
        """Save multiple imports and legacy attachments together."""

        with self.user_fixture() as fixture:

            materials = [
                self.create_import_with_images(
                    fixture,
                    image_count,
                )
                for image_count in (1, 2, 3)
            ]

            pdfs = [
                self.create_pdf(fixture)
                for _ in range(2)
            ]

            videos = [
                self.create_video(fixture)
                for _ in range(3)
            ]

            materials.sort(
                key=lambda item: item["import_id"],
                reverse=True,
            )

            pdfs.sort(
                key=lambda item: item["pdf_id"],
                reverse=True,
            )

            videos.sort(
                key=lambda item: item["video_id"],
                reverse=True,
            )

            self.assert_mixed_media_save(
                fixture,
                imports=materials,
                pdfs=pdfs,
                videos=videos,
            )


    def assert_edited_media_save(
        self,
        fixture,
        html,
        *,
        imports=(),
        pdfs=(),
        videos=(),
        image_ids=(),
    ):
        """Verify edited HTML and one-time media binding."""

        from app.video_links import extract_video_ids

        imports = tuple(imports)
        pdfs = tuple(pdfs)
        videos = tuple(videos)

        expected_pdf_ids = {
            material["pdf_id"]
            for material in imports + pdfs
        }

        expected_video_ids = {
            material["video_id"]
            for material in videos
        }

        self.assertEqual(
            len(expected_pdf_ids),
            len(imports) + len(pdfs),
        )

        self.assertEqual(
            len(expected_video_ids),
            len(videos),
        )

        before_imports = {
            material["import_id"]:
                self.assert_import_ready(material)
            for material in imports
        }

        before_images = {
            material["import_id"]:
                self.snapshot_images(material)
            for material in imports
        }

        before_pdfs = {
            material["pdf_id"]:
                self.assert_pdf_bound(material, None)
            for material in pdfs
        }

        before_videos = {
            material["video_id"]:
                self.assert_video_bound(material, None)
            for material in videos
        }

        revisions = {
            material["import_id"]: material["revision"]
            for material in imports
        }

        result = self.call_create(
            fixture,
            content=html,
            pdf_import_revisions=revisions,
        )

        self.assertEqual(set(result), {"id", "current_version"})
        self.assertEqual(result["current_version"], 1)

        page_id = result["id"]

        state = self.assert_created_article(
            fixture,
            page_id,
            html,
        )

        stored_html = self.assert_saved_article_references(
            state,
            expected_pdf_ids,
            set(image_ids),
        )

        self.assertEqual(
            extract_video_ids(stored_html),
            expected_video_ids,
        )

        for material in imports:

            import_id = material["import_id"]

            self.assert_import_metadata_transition(
                material,
                before_imports[import_id],
                page_id,
            )

            self.assertEqual(
                self.snapshot_images(material),
                before_images[import_id],
            )

        for material in pdfs:

            self.assertEqual(
                self.assert_pdf_bound(material, page_id),
                {
                    **before_pdfs[material["pdf_id"]],
                    "page_id": str(page_id),
                },
            )

        for material in videos:

            self.assertEqual(
                self.assert_video_bound(material, page_id),
                {
                    **before_videos[material["video_id"]],
                    "page_id": str(page_id),
                },
            )

        for table, expected_ids in (
            ("pdf_uploads", expected_pdf_ids),
            ("video_uploads", expected_video_ids),
        ):

            rows = self.fetch_rows(
                f"""
                SELECT id::text
                FROM {table}
                WHERE page_id = %s
                ORDER BY id
                """,
                (page_id,),
            )

            self.assertEqual(
                rows,
                [(item,) for item in sorted(expected_ids)],
            )

        return page_id, stored_html


    def test_create_duplicate_ordinary_pdf_references(self):
        """Preserve duplicate PDF references with one binding."""

        with self.user_fixture() as fixture:

            pdf = self.create_pdf(fixture)

            html = (
                "<h2>Первый раздел</h2>"
                + pdf["html"]
                + "<h2>Второй раздел</h2>"
                + pdf["html"]
                + pdf["html"]
            )

            _, stored = self.assert_edited_media_save(
                fixture,
                html,
                pdfs=(pdf,),
            )

            self.assertEqual(
                stored.count(pdf["pdf_id"]),
                3,
            )


    def test_create_duplicate_ordinary_video_references(self):
        """Preserve duplicate video references with one binding."""

        with self.user_fixture() as fixture:

            video = self.create_video(fixture)

            html = (
                "<p>Первое размещение</p>"
                + video["html"]
                + "<p>Повторное размещение</p>"
                + video["html"]
                + video["html"]
            )

            _, stored = self.assert_edited_media_save(
                fixture,
                html,
                videos=(video,),
            )

            self.assertEqual(
                stored.count(video["video_id"]),
                3,
            )


    def test_create_duplicate_import_material_references(self):
        """Repeated import references increment revision once."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                1,
            )

            pdf_html = (
                '<div data-pdf-id="'
                + material["pdf_id"]
                + '"></div>'
            )

            image_html = material["image_html"]

            html = (
                "<h2>Повторяющиеся материалы</h2>"
                + pdf_html
                + image_html
                + pdf_html
                + image_html
                + pdf_html
                + image_html
            )

            _, stored = self.assert_edited_media_save(
                fixture,
                html,
                imports=(material,),
                image_ids=(material["image_id"],),
            )

            self.assertEqual(
                stored.count(material["pdf_id"]),
                3,
            )

            self.assertEqual(
                stored.count(material["image_id"]),
                3,
            )


    def test_create_import_with_edited_text_and_reordered_media(self):
        """Save user-edited text and reordered import materials."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                3,
            )

            images = self.snapshot_images(material)

            image_ids = [
                str(image["id"])
                for image in images
            ]

            pdf_html = (
                '<div data-pdf-id="'
                + material["pdf_id"]
                + '"></div>'
            )

            image_html = "".join(
                '<img src="/api/pdf-images/'
                + image_id
                + '">'
                for image_id in reversed(image_ids)
            )

            html = (
                "<h1>Новый заголовок пользователя</h1>"
                + "<p>Полностью изменённый текст.</p>"
                + image_html
                + "<h2>Исходный документ</h2>"
                + pdf_html
            )

            _, stored = self.assert_edited_media_save(
                fixture,
                html,
                imports=(material,),
                image_ids=image_ids,
            )

            self.assertIn(
                "<h1>Новый заголовок пользователя</h1>",
                stored,
            )

            self.assertNotIn(
                "Imported article text",
                stored,
            )

            positions = [
                stored.index(image_id)
                for image_id in reversed(image_ids)
            ]

            self.assertEqual(
                positions,
                sorted(positions),
            )

            self.assertLess(
                positions[-1],
                stored.index(material["pdf_id"]),
            )


    def test_create_import_without_any_preview_images(self):
        """Allow removal of every image while retaining the PDF."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                3,
            )

            html = (
                "<h2>Статья без изображений</h2>"
                "<p>Оставлен только текст и документ.</p>"
                '<div data-pdf-id="'
                + material["pdf_id"]
                + '"></div>'
            )

            _, stored = self.assert_edited_media_save(
                fixture,
                html,
                imports=(material,),
                image_ids=(),
            )

            self.assertNotIn("<img", stored)

            self.assertEqual(
                len(self.snapshot_images(material)),
                3,
            )


    def test_create_article_excluding_entire_second_import(self):
        """Leave a fully omitted import ready and unchanged."""

        with self.user_fixture() as fixture:

            included = self.create_import_with_images(
                fixture,
                2,
            )

            excluded = self.create_import_with_images(
                fixture,
                3,
            )

            before_excluded = self.assert_import_ready(
                excluded,
            )

            before_excluded_images = self.snapshot_images(
                excluded,
            )

            included_images = self.snapshot_images(
                included,
            )

            html = (
                "<h2>Выбранный документ</h2>"
                + included["html"]
            )

            _, stored = self.assert_edited_media_save(
                fixture,
                html,
                imports=(included,),
                image_ids=[
                    str(image["id"])
                    for image in included_images
                ],
            )

            self.assertNotIn(
                excluded["pdf_id"],
                stored,
            )

            for image in before_excluded_images:

                self.assertNotIn(
                    str(image["id"]),
                    stored,
                )

            self.assertEqual(
                self.assert_import_ready(excluded),
                before_excluded,
            )

            self.assertEqual(
                self.snapshot_images(excluded),
                before_excluded_images,
            )


    @contextmanager
    def extra_label_fixture(self, fixture, suffixes):
        """Provide unique labels and remove only fixture-owned rows."""

        prefix = fixture["label"]

        names = [
            prefix + "_" + suffix
            for suffix in suffixes
        ]

        self.assertEqual(
            len(names),
            len(set(names)),
        )

        self.assertTrue(
            all(len(name) <= 100 for name in names)
        )

        self.assertEqual(
            self.fetch_rows(
                "SELECT id FROM labels WHERE name = ANY(%s)",
                (names,),
            ),
            [],
        )

        try:
            yield names

        finally:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        DELETE FROM labels
                        WHERE name = ANY(%s)
                        """,
                        (names,),
                    )

                conn.commit()

            self.assertEqual(
                self.fetch_rows(
                    "SELECT id FROM labels WHERE name = ANY(%s)",
                    (names,),
                ),
                [],
            )


    def assert_import_article_structure(
        self,
        fixture,
        material,
        page_id,
        html,
        expected_labels,
        *,
        parent_id=None,
        competency=None,
        title="PDF PG article",
    ):
        """Verify a specific committed article and its structure."""

        from app import content as safe_content
        from app.pdf_links import extract_pdf_ids
        from app.pdf_image_references import extract_pdf_image_ids

        pages = self.fetch_rows(
            """
            SELECT to_jsonb(p)
            FROM pages AS p
            WHERE id = %s
            """,
            (page_id,),
        )

        self.assertEqual(len(pages), 1)

        page = pages[0][0]

        self.assertEqual(page["id"], str(page_id))
        self.assertEqual(page["space_id"], fixture["space_id"])
        self.assertEqual(page["created_by"], fixture["user_id"])
        self.assertEqual(page["updated_by"], fixture["user_id"])
        self.assertEqual(page["title"], title)
        self.assertEqual(page["status"], "draft")
        self.assertEqual(page["current_version"], 1)
        self.assertIsNone(page["deleted_at"])

        self.assertEqual(
            page["parent_id"],
            str(parent_id) if parent_id else None,
        )

        revisions = self.fetch_rows(
            """
            SELECT to_jsonb(r)
            FROM page_revisions AS r
            WHERE page_id = %s
            ORDER BY version
            """,
            (page_id,),
        )

        self.assertEqual(len(revisions), 1)

        revision = revisions[0][0]

        self.assertEqual(revision["page_id"], str(page_id))
        self.assertEqual(revision["version"], 1)
        self.assertEqual(revision["title"], title)
        self.assertEqual(revision["editor_id"], fixture["user_id"])

        expected_content = {
            "html": safe_content.clean(html),
        }

        if competency is not None:
            expected_content["competency"] = competency

        self.assertEqual(
            revision["competency_id"],
            competency["id"] if competency else None,
        )

        self.assertEqual(
            revision["content"],
            expected_content,
        )

        label_rows = self.fetch_rows(
            """
            SELECT l.id::text, l.name
            FROM page_labels AS pl
            JOIN labels AS l
                ON l.id = pl.label_id
            WHERE pl.page_id = %s
            ORDER BY l.name
            """,
            (page_id,),
        )

        self.assertEqual(
            [row[1] for row in label_rows],
            sorted(expected_labels),
        )

        self.assertEqual(
            len(label_rows),
            len(set(expected_labels)),
        )

        audit_rows = self.fetch_rows(
            """
            SELECT to_jsonb(a)
            FROM audit_log AS a
            WHERE object_id = %s
              AND action = 'page.create'
            """,
            (page_id,),
        )

        self.assertEqual(len(audit_rows), 1)

        audit = audit_rows[0][0]

        self.assertEqual(audit["actor_id"], fixture["user_id"])
        self.assertEqual(audit["action"], "page.create")
        self.assertEqual(audit["object_type"], "page")
        self.assertEqual(audit["object_id"], str(page_id))
        self.assertEqual(audit["event_data"], {})

        stored_html = revision["content"]["html"]

        self.assertEqual(
            extract_pdf_ids(stored_html),
            {material["pdf_id"]},
        )

        self.assertEqual(
            extract_pdf_image_ids(stored_html),
            extract_pdf_image_ids(safe_content.clean(html)),
        )

        return {
            "page": page,
            "revision": revision,
            "labels": dict(
                (name, label_id)
                for label_id, name in label_rows
            ),
            "audit": audit,
        }


    def assert_import_save_with_labels(
        self,
        fixture,
        labels,
        expected_labels,
    ):
        """Verify labels together with permanent PDF binding."""

        material = self.create_import_with_images(
            fixture,
            1,
        )

        before = self.assert_import_ready(material)
        before_images = self.snapshot_images(material)

        result = self.call_create(
            fixture,
            content=material["html"],
            labels=labels,
            pdf_import_revisions={
                material["import_id"]: material["revision"],
            },
        )

        self.assertEqual(set(result), {"id", "current_version"})
        self.assertEqual(result["current_version"], 1)

        page_id = result["id"]

        state = self.assert_import_article_structure(
            fixture,
            material,
            page_id,
            material["html"],
            expected_labels,
        )

        self.assert_import_metadata_transition(
            material,
            before,
            page_id,
        )

        self.assertEqual(
            self.snapshot_images(material),
            before_images,
        )

        from app.pdf_image_references import extract_pdf_image_ids

        self.assertEqual(
            extract_pdf_image_ids(
                state["revision"]["content"]["html"]
            ),
            {material["image_id"]},
        )

        self.assertEqual(
            self.fetch_rows(
                """
                SELECT count(*)
                FROM pages
                WHERE space_id = %s
                """,
                (fixture["space_id"],),
            ),
            [(1,)],
        )

        return state


    def test_create_import_with_multiple_labels(self):
        """Save several labels together with imported materials."""

        with self.user_fixture() as fixture:
            with self.extra_label_fixture(
                fixture,
                ("instruction", "document"),
            ) as extra:

                labels = [fixture["label"], *extra]

                state = self.assert_import_save_with_labels(
                    fixture,
                    labels,
                    labels,
                )

                self.assertEqual(len(state["labels"]), 3)


    def test_create_import_with_normalized_duplicate_labels(self):
        """Normalize whitespace and case without duplicate labels."""

        with self.user_fixture() as fixture:
            with self.extra_label_fixture(
                fixture,
                ("normalized",),
            ) as extra:

                first = fixture["label"]
                second = extra[0]

                labels = [
                    first,
                    first.upper(),
                    "  " + first + "  ",
                    second,
                    second.upper(),
                    "  " + second + "  ",
                    "",
                    "   ",
                ]

                state = self.assert_import_save_with_labels(
                    fixture,
                    labels,
                    [first, second],
                )

                self.assertEqual(len(state["labels"]), 2)


    def test_create_import_reuses_existing_label(self):
        """Reuse the existing catalog label identifier."""

        with self.user_fixture() as fixture:

            label_id = str(uuid4())

            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO labels(id, name)
                        VALUES (%s, %s)
                        """,
                        (label_id, fixture["label"]),
                    )

                conn.commit()

            before = self.fetch_rows(
                """
                SELECT to_jsonb(l)
                FROM labels AS l
                WHERE id = %s
                """,
                (label_id,),
            )

            self.assertEqual(len(before), 1)

            state = self.assert_import_save_with_labels(
                fixture,
                [fixture["label"]],
                [fixture["label"]],
            )

            self.assertEqual(
                state["labels"],
                {fixture["label"]: label_id},
            )

            self.assertEqual(
                self.fetch_rows(
                    """
                    SELECT to_jsonb(l)
                    FROM labels AS l
                    WHERE name = %s
                    """,
                    (fixture["label"],),
                ),
                before,
            )


    def test_create_import_without_labels(self):
        """Allow an imported draft with no labels."""

        with self.user_fixture() as fixture:

            state = self.assert_import_save_with_labels(
                fixture,
                [],
                [],
            )

            self.assertEqual(state["labels"], {})

            self.assertEqual(
                self.fetch_rows(
                    "SELECT id FROM labels WHERE name = %s",
                    (fixture["label"],),
                ),
                [],
            )


    @contextmanager
    def hierarchy_fixture(self, fixture):
        """Remove fixture hierarchy links before ordinary cleanup."""

        try:
            yield

        finally:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE pages
                        SET parent_id = NULL
                        WHERE space_id = %s
                          AND parent_id IS NOT NULL
                        """,
                        (fixture["space_id"],),
                    )

                conn.commit()


    def assert_hierarchy_import_save(
        self,
        fixture,
        parent_id,
        *,
        title="PDF PG child article",
    ):
        """Save an import under an existing parent article."""

        material = self.create_import_with_images(
            fixture,
            2,
        )

        before = self.assert_import_ready(material)
        before_images = self.snapshot_images(material)

        before_articles = self.snapshot_article_state(
            fixture,
        )

        result = self.call_create(
            fixture,
            title=title,
            parent_id=parent_id,
            content=material["html"],
            pdf_import_revisions={
                material["import_id"]: material["revision"],
            },
        )

        self.assertEqual(set(result), {"id", "current_version"})
        self.assertEqual(result["current_version"], 1)

        page_id = result["id"]

        state = self.assert_import_article_structure(
            fixture,
            material,
            page_id,
            material["html"],
            [fixture["label"]],
            parent_id=parent_id,
            title=title,
        )

        self.assert_import_metadata_transition(
            material,
            before,
            page_id,
        )

        self.assertEqual(
            self.snapshot_images(material),
            before_images,
        )

        from app.pdf_image_references import extract_pdf_image_ids

        self.assertEqual(
            extract_pdf_image_ids(
                state["revision"]["content"]["html"]
            ),
            {
                str(image["id"])
                for image in before_images
            },
        )

        after_articles = self.snapshot_article_state(
            fixture,
        )

        for key in (
            "pages",
            "revisions",
            "page_labels",
            "audit",
        ):

            self.assertEqual(
                len(after_articles[key]),
                len(before_articles[key]) + 1,
                key,
            )

            for row in before_articles[key]:
                self.assertIn(
                    row,
                    after_articles[key],
                    key,
                )

        self.assertEqual(
            after_articles["labels"],
            before_articles["labels"],
        )

        return page_id


    def test_create_import_as_child_article(self):
        """Bind imported materials to a child article."""

        with self.user_fixture() as fixture:
            with self.hierarchy_fixture(fixture):

                parent = self.call_create(
                    fixture,
                    title="PDF PG parent article",
                    content="<p>Parent article</p>",
                )

                parent_id = parent["id"]

                child_id = self.assert_hierarchy_import_save(
                    fixture,
                    parent_id,
                )

                self.assertNotEqual(
                    child_id,
                    parent_id,
                )

                self.assertEqual(
                    self.fetch_rows(
                        """
                        SELECT parent_id::text
                        FROM pages
                        WHERE id = %s
                        """,
                        (child_id,),
                    ),
                    [(str(parent_id),)],
                )


    def test_create_import_in_multilevel_hierarchy(self):
        """Preserve a three-level article hierarchy."""

        with self.user_fixture() as fixture:
            with self.hierarchy_fixture(fixture):

                root = self.call_create(
                    fixture,
                    title="PDF PG root article",
                    content="<p>Root article</p>",
                )

                root_id = root["id"]

                middle_id = self.assert_hierarchy_import_save(
                    fixture,
                    root_id,
                    title="PDF PG middle article",
                )

                leaf_id = self.assert_hierarchy_import_save(
                    fixture,
                    middle_id,
                    title="PDF PG leaf article",
                )

                rows = self.fetch_rows(
                    """
                    SELECT id::text, parent_id::text
                    FROM pages
                    WHERE space_id = %s
                    ORDER BY id
                    """,
                    (fixture["space_id"],),
                )

                self.assertEqual(
                    dict(rows),
                    {
                        str(root_id): None,
                        str(middle_id): str(root_id),
                        str(leaf_id): str(middle_id),
                    },
                )

                self.assertEqual(
                    len(
                        self.snapshot_article_state(
                            fixture,
                        )["revisions"]
                    ),
                    3,
                )


    def test_create_import_rejects_missing_parent(self):
        """Reject an unknown parent without binding materials."""

        with self.user_fixture() as fixture:

            material = self.create_import_with_images(
                fixture,
                1,
            )

            parent_id = str(uuid4())

            self.assertEqual(
                self.fetch_rows(
                    "SELECT id FROM pages WHERE id = %s",
                    (parent_id,),
                ),
                [],
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]: material["revision"],
                },
                "403 Forbidden",
                "Invalid parent",
                imports=(material,),
                parent_id=parent_id,
            )


    def test_create_import_rejects_foreign_space_parent(self):
        """Reject a parent from another private space."""

        with self.user_fixture() as fixture:
            with self.user_fixture() as other:

                parent = self.call_create(
                    other,
                    title="PDF PG foreign parent",
                    content="<p>Foreign parent</p>",
                )

                material = self.create_import_with_images(
                    fixture,
                    1,
                )

                self.assert_security_rejected(
                    fixture,
                    material["html"],
                    {
                        material["import_id"]:
                            material["revision"],
                    },
                    "403 Forbidden",
                    "Invalid parent",
                    imports=(material,),
                    other_fixtures=(other,),
                    parent_id=parent["id"],
                )


    def test_create_import_rejects_deleted_parent(self):
        """Reject a soft-deleted parent in the same space."""

        with self.user_fixture() as fixture:

            parent = self.call_create(
                fixture,
                title="PDF PG deleted parent",
                content="<p>Deleted parent</p>",
            )

            parent_id = parent["id"]

            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE pages
                        SET deleted_at = clock_timestamp()
                        WHERE id = %s
                          AND space_id = %s
                        """,
                        (
                            parent_id,
                            fixture["space_id"],
                        ),
                    )

                    self.assertEqual(cur.rowcount, 1)

                conn.commit()

            material = self.create_import_with_images(
                fixture,
                1,
            )

            self.assert_security_rejected(
                fixture,
                material["html"],
                {
                    material["import_id"]: material["revision"],
                },
                "403 Forbidden",
                "Invalid parent",
                imports=(material,),
                parent_id=parent_id,
            )


    @contextmanager
    def competency_fixture(
        self,
        *,
        competency_active=True,
        category_active=True,
    ):
        """Create an isolated competency and its category."""

        category_id = str(uuid4())
        competency_id = str(uuid4())

        suffix = uuid4().hex

        category_code = "pdf_pg_cat_" + suffix
        competency_code = "pdf_pg_comp_" + suffix

        competency_name = "PDF PG competency"

        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO competency_categories (
                        id, code, name, is_active
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        category_id,
                        category_code,
                        "PDF PG competency category",
                        category_active,
                    ),
                )

                cur.execute(
                    """
                    INSERT INTO competencies (
                        id, category_id, code,
                        name, is_active
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        competency_id,
                        category_id,
                        competency_code,
                        competency_name,
                        competency_active,
                    ),
                )

            conn.commit()

        competency = {
            "id": competency_id,
            "code": competency_code,
            "name": competency_name,
        }

        try:
            yield competency

        finally:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT count(*)
                        FROM page_revisions
                        WHERE competency_id = %s
                        """,
                        (competency_id,),
                    )

                    self.assertEqual(
                        cur.fetchone()[0],
                        0,
                        "Competency still referenced by revisions",
                    )

                    cur.execute(
                        """
                        DELETE FROM competencies
                        WHERE id = %s
                        """,
                        (competency_id,),
                    )

                    self.assertEqual(cur.rowcount, 1)

                    cur.execute(
                        """
                        DELETE FROM competency_categories
                        WHERE id = %s
                        """,
                        (category_id,),
                    )

                    self.assertEqual(cur.rowcount, 1)

                conn.commit()

            self.assertEqual(
                self.fetch_rows(
                    "SELECT id FROM competencies WHERE id = %s",
                    (competency_id,),
                ),
                [],
            )

            self.assertEqual(
                self.fetch_rows(
                    """
                    SELECT id
                    FROM competency_categories
                    WHERE id = %s
                    """,
                    (category_id,),
                ),
                [],
            )


    def snapshot_competency_catalog(self, competency):
        """Read committed competency and category metadata."""

        rows = self.fetch_rows(
            """
            SELECT to_jsonb(c), to_jsonb(cc)
            FROM competencies AS c
            JOIN competency_categories AS cc
                ON cc.id = c.category_id
            WHERE c.id = %s
            """,
            (competency["id"],),
        )

        self.assertEqual(len(rows), 1)

        return {
            "competency": rows[0][0],
            "category": rows[0][1],
        }


    def assert_competency_import_save(
        self,
        fixture,
        competency,
        *,
        parent_id=None,
        labels=None,
    ):
        """Verify competency selection and permanent PDF binding."""

        material = self.create_import_with_images(
            fixture,
            2,
        )

        if labels is None:
            labels = [fixture["label"]]

        before = self.assert_import_ready(material)
        before_images = self.snapshot_images(material)

        before_articles = self.snapshot_article_state(
            fixture,
        )

        before_catalog = (
            self.snapshot_competency_catalog(competency)
            if competency is not None
            else None
        )

        result = self.call_create(
            fixture,
            content=material["html"],
            parent_id=parent_id,
            labels=labels,
            competency_id=(
                competency["id"]
                if competency is not None
                else None
            ),
            pdf_import_revisions={
                material["import_id"]: material["revision"],
            },
        )

        self.assertEqual(set(result), {"id", "current_version"})
        self.assertEqual(result["current_version"], 1)

        page_id = result["id"]

        state = self.assert_import_article_structure(
            fixture,
            material,
            page_id,
            material["html"],
            labels,
            parent_id=parent_id,
            competency=competency,
        )

        self.assert_import_metadata_transition(
            material,
            before,
            page_id,
        )

        self.assertEqual(
            self.snapshot_images(material),
            before_images,
        )

        from app.pdf_image_references import extract_pdf_image_ids

        self.assertEqual(
            extract_pdf_image_ids(
                state["revision"]["content"]["html"]
            ),
            {
                str(image["id"])
                for image in before_images
            },
        )

        self.assertEqual(len(before_images), 2)

        if competency is not None:
            self.assertEqual(
                self.snapshot_competency_catalog(
                    competency,
                ),
                before_catalog,
            )

        after_articles = self.snapshot_article_state(
            fixture,
        )

        for key in ("pages", "revisions", "audit"):
            self.assertEqual(
                len(after_articles[key]),
                len(before_articles[key]) + 1,
                key,
            )

            for row in before_articles[key]:
                self.assertIn(
                    row,
                    after_articles[key],
                    key,
                )

        self.assertEqual(
            len(after_articles["page_labels"]),
            len(before_articles["page_labels"]) + len(labels),
        )

        for row in before_articles["page_labels"]:
            self.assertIn(
                row,
                after_articles["page_labels"],
            )

        return state


    def assert_competency_import_rejected(
        self,
        fixture,
        competency_id,
        *,
        competency=None,
    ):
        """Reject invalid competency without changing import state."""

        material = self.create_import_with_images(
            fixture,
            1,
        )

        before_catalog = (
            self.snapshot_competency_catalog(competency)
            if competency is not None
            else None
        )

        before = self.assert_import_ready(material)

        self.assert_security_rejected(
            fixture,
            material["html"],
            {
                material["import_id"]: material["revision"],
            },
            "409 Conflict",
            "Выбор больше недоступен в карте отдела автора. Обновите варианты и проверьте компетенции. Черновик не изменён.",
            imports=(material,),
            expected_code="article_competency_options_changed",
            competency_id=competency_id,
        )

        self.assertEqual(
            self.assert_import_ready(material),
            before,
        )

        if competency is not None:
            self.assertEqual(
                self.snapshot_competency_catalog(
                    competency,
                ),
                before_catalog,
            )


    def test_create_import_with_active_competency(self):
        """Save an active competency and its historical snapshot."""

        with self.competency_fixture() as competency:
            with self.user_fixture(competency=competency) as fixture:

                state = self.assert_competency_import_save(
                    fixture,
                    competency,
                )

                page_id = state["page"]["id"]

                before_articles = self.snapshot_article_state(
                    fixture,
                )

                self.assertEqual(
                    state["revision"]["content"]["competency"],
                    competency,
                )

                with self.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE competencies
                            SET name = %s,
                                code = %s,
                                updated_at = clock_timestamp()
                            WHERE id = %s
                            """,
                            (
                                "PDF PG renamed competency",
                                competency["code"] + "_renamed",
                                competency["id"],
                            ),
                        )

                        self.assertEqual(cur.rowcount, 1)

                    conn.commit()

                catalog = self.snapshot_competency_catalog(
                    competency,
                )

                self.assertNotEqual(
                    catalog["competency"]["name"],
                    competency["name"],
                )

                self.assertNotEqual(
                    catalog["competency"]["code"],
                    competency["code"],
                )

                self.assertEqual(
                    self.snapshot_article_state(fixture),
                    before_articles,
                )

                rows = self.fetch_rows(
                    """
                    SELECT competency_id::text,
                           content -> 'competency'
                    FROM page_revisions
                    WHERE page_id = %s
                      AND version = 1
                    """,
                    (page_id,),
                )

                self.assertEqual(
                    rows,
                    [(competency["id"], competency)],
                )


    def test_create_import_with_null_competency(self):
        """Allow an explicit null competency for an imported draft."""

        with self.user_fixture() as fixture:

            state = self.assert_competency_import_save(
                fixture,
                None,
            )

            self.assertIsNone(
                state["revision"]["competency_id"],
            )

            self.assertNotIn(
                "competency",
                state["revision"]["content"],
            )


    def test_create_import_rejects_unknown_competency(self):
        """Reject a valid UUID absent from the catalog."""

        with self.user_fixture() as fixture:

            competency_id = str(uuid4())

            self.assertEqual(
                self.fetch_rows(
                    "SELECT id FROM competencies WHERE id = %s",
                    (competency_id,),
                ),
                [],
            )

            self.assert_competency_import_rejected(
                fixture,
                competency_id,
            )


    def test_create_import_rejects_inactive_competency(self):
        """Reject an inactive competency in an active category."""

        with self.competency_fixture(
            competency_active=False,
        ) as competency:
            with self.user_fixture(competency=competency) as fixture:

                catalog = self.snapshot_competency_catalog(
                    competency,
                )

                self.assertFalse(
                    catalog["competency"]["is_active"],
                )

                self.assertTrue(
                    catalog["category"]["is_active"],
                )

                self.assert_competency_import_rejected(
                    fixture,
                    competency["id"],
                    competency=competency,
                )


    def test_create_import_rejects_inactive_category(self):
        """Reject an active competency in an inactive category."""

        with self.competency_fixture(
            category_active=False,
        ) as competency:
            with self.user_fixture(competency=competency) as fixture:

                catalog = self.snapshot_competency_catalog(
                    competency,
                )

                self.assertTrue(
                    catalog["competency"]["is_active"],
                )

                self.assertFalse(
                    catalog["category"]["is_active"],
                )

                self.assert_competency_import_rejected(
                    fixture,
                    competency["id"],
                    competency=competency,
                )


    def test_create_import_with_full_article_structure(self):
        """Save hierarchy, labels, competency and PDF together."""

        with self.competency_fixture() as competency:
            with self.user_fixture(competency=competency) as fixture:
                with self.hierarchy_fixture(fixture):
                    with self.extra_label_fixture(
                        fixture,
                        ("training", "document"),
                    ) as extra:

                        parent = self.call_create(
                            fixture,
                            title="PDF PG training parent",
                            content="<p>Training articles</p>",
                        )

                        parent_id = parent["id"]

                        labels = [
                            fixture["label"],
                            *extra,
                        ]

                        state = self.assert_competency_import_save(
                            fixture,
                            competency,
                            parent_id=parent_id,
                            labels=labels,
                        )

                        self.assertEqual(
                            state["page"]["parent_id"],
                            str(parent_id),
                        )

                        self.assertEqual(
                            state["revision"]["competency_id"],
                            competency["id"],
                        )

                        self.assertEqual(
                            state["revision"]["content"]["competency"],
                            competency,
                        )

                        self.assertEqual(
                            set(state["labels"]),
                            set(labels),
                        )

                        rows = self.fetch_rows(
                            """
                            SELECT id::text, parent_id::text
                            FROM pages
                            WHERE space_id = %s
                            ORDER BY id
                            """,
                            (fixture["space_id"],),
                        )

                        self.assertEqual(
                            dict(rows),
                            {
                                str(parent_id): None,
                                state["page"]["id"]: str(parent_id),
                            },
                        )













if __name__ == "__main__":
    unittest.main()
