"""HTTP page creation with real PDF binding and mocked SQL."""

import unittest
import uuid

from unittest.mock import patch

import test_pdf_page_create_http as infrastructure

from app import pdf_import_binding
from app.handlers import pages


REAL_BINDING = pdf_import_binding.bind_page_imports


class PDFPageCreateBindingTests(unittest.TestCase):

    call_api = infrastructure.PDFPageCreateHTTPTests.call_api

    assert_committed = (
        infrastructure.PDFPageCreateHTTPTests.assert_committed
    )

    assert_rolled_back = (
        infrastructure.PDFPageCreateHTTPTests.assert_rolled_back
    )

    successful_binding = (
        infrastructure.PDFPageCreateHTTPTests.successful_binding
    )

    successful_audit = (
        infrastructure.PDFPageCreateHTTPTests.successful_audit
    )

    def setUp(self):
        infrastructure.PDFPageCreateHTTPTests.setUp(self)

        self.imports = {}
        self.pdfs = {}
        self.images = {}

        self.saved_updates = []
        self.pdf_updates = []
        self.sql_calls = []

        self.binding.side_effect = self.invoke_real_binding
        self.query.side_effect = self.query_sql
        self.execute.side_effect = self.execute_sql

        permission = patch.object(
            pages.access,
            "page",
            return_value=True,
        )

        self.page_access = permission.start()
        self.addCleanup(permission.stop)

    def invoke_real_binding(self, *args, **kwargs):
        self.events.append("binding")

        return REAL_BINDING(*args, **kwargs)

    def pdf_html(self, pdf_id):
        return f'<div data-pdf-id="{pdf_id}"></div>'

    def image_html(self, image_id):
        return f'<img src="/api/pdf-images/{image_id}">'

    def add_pdf(self, pdf_id=None):
        pdf_id = pdf_id or str(uuid.uuid4())

        self.pdfs[pdf_id] = {
            "id": pdf_id,
            "uploaded_by": self.user_id,
            "page_id": None,
        }

        return pdf_id

    def add_import(
        self,
        import_id=None,
        pdf_id=None,
        revision=3,
        with_image=False,
    ):
        import_id = import_id or str(uuid.uuid4())
        pdf_id = self.add_pdf(pdf_id)

        html = self.pdf_html(pdf_id)

        image_id = None

        if with_image:
            image_id = str(uuid.uuid4())

            self.images[image_id] = {
                "id": image_id,
                "import_id": import_id,
            }

            html += self.image_html(image_id)

        self.imports[import_id] = {
            "id": import_id,
            "pdf_id": pdf_id,
            "space_id": self.space_id,
            "status": "ready",
            "revision": revision,
            "preview_html": html,
            "expired": False,
        }

        return import_id, pdf_id, image_id, html

    def import_row(self, import_id):
        job = self.imports[import_id]
        pdf = self.pdfs[job["pdf_id"]]

        return {
            **job,
            "uploaded_by": pdf["uploaded_by"],
            "page_id": pdf["page_id"],
        }

    def query_sql(
        self,
        sql,
        params=(),
        one=False,
        conn=None,
    ):
        self.assertIs(conn, self.connection)

        sql = " ".join(sql.split())

        self.sql_calls.append(("query", sql, params))

        if sql.startswith("INSERT INTO pages("):
            self.assertTrue(one)
            return {"id": self.page_id}

        if sql.startswith("SELECT * FROM pages"):
            self.assertTrue(one)
            self.assertEqual(params, (self.page_id,))

            return {
                "id": self.page_id,
                "space_id": self.space_id,
                "created_by": self.user_id,
                "status": "draft",
                "deleted_at": None,
            }

        if (
            sql.startswith("SELECT id, import_id")
            and "FROM pdf_import_images" in sql
        ):
            return [
                dict(self.images[image_id])
                for image_id in params[0]
                if image_id in self.images
            ]

        if (
            sql.startswith("SELECT id FROM pdf_imports")
            and "WHERE pdf_id = ANY" in sql
        ):
            return [
                {"id": import_id}
                for import_id, job in sorted(
                    self.imports.items()
                )
                if job["pdf_id"] in params[0]
            ]

        if sql.startswith(
            "SELECT id, pdf_id FROM pdf_imports"
        ):
            self.assertIn("FOR UPDATE", sql)

            return [
                {
                    "id": import_id,
                    "pdf_id": self.imports[import_id]["pdf_id"],
                }
                for import_id in params[0]
                if import_id in self.imports
            ]

        if (
            sql.startswith("SELECT id FROM pdf_uploads")
            and "FOR UPDATE" in sql
        ):
            return [
                {"id": pdf_id}
                for pdf_id in params[0]
                if pdf_id in self.pdfs
            ]

        if (
            sql.startswith(
                "SELECT id, uploaded_by, page_id"
            )
            and "FROM pdf_uploads" in sql
        ):
            self.assertIn("FOR UPDATE", sql)

            return [
                dict(self.pdfs[pdf_id])
                for pdf_id in params[0]
                if pdf_id in self.pdfs
            ]

        if (
            sql.startswith("SELECT i.id,")
            and "FROM pdf_imports AS i" in sql
            and "JOIN pdf_uploads AS p" in sql
        ):
            return [
                self.import_row(import_id)
                for import_id in params[0]
                if import_id in self.imports
            ]

        if sql.startswith("UPDATE pdf_imports AS i"):
            self.assertTrue(one)

            (
                import_id,
                space_id,
                revision,
                user_id,
                page_id,
            ) = params

            job = self.imports[import_id]
            pdf = self.pdfs[job["pdf_id"]]

            if not (
                job["status"] == "ready"
                and job["revision"] == revision
                and job["space_id"] == space_id
                and not job["expired"]
                and pdf["uploaded_by"] == user_id
                and pdf["page_id"] == page_id
            ):
                return None

            job["status"] = "saved"
            job["revision"] += 1

            self.saved_updates.append(import_id)

            return {
                "id": import_id,
                "revision": job["revision"],
            }

        self.fail(f"Unexpected SQL query: {sql}")

    def execute_sql(
        self,
        sql,
        params=(),
        conn=None,
    ):
        self.assertIs(conn, self.connection)

        sql = " ".join(sql.split())

        self.sql_calls.append(("execute", sql, params))

        if sql.startswith("INSERT INTO page_revisions("):
            return 1

        if sql.startswith("UPDATE pdf_uploads SET page_id"):
            page_id, pdf_ids = params

            self.assertEqual(
                list(pdf_ids),
                sorted(pdf_ids),
            )

            count = 0

            for pdf_id in pdf_ids:
                pdf = self.pdfs[pdf_id]

                if pdf["page_id"] is None:
                    pdf["page_id"] = page_id
                    self.pdf_updates.append(pdf_id)
                    count += 1

            return count

        self.fail(f"Unexpected SQL execution: {sql}")

    def save_article(self, html, revisions=None):
        self.payload["content"] = html

        if revisions is not None:
            self.payload["pdf_import_revisions"] = revisions

        return self.call_api()

    def assert_success(self, response):
        status, body = response

        self.assertEqual(status.split()[0], "200", body)
        self.assertEqual(body, {"id": self.page_id, "current_version": 1})

        self.binding.assert_called_once()
        self.assert_committed()

    def assert_import_saved(self, import_id, revision=4):
        job = self.imports[import_id]

        self.assertEqual(job["status"], "saved")
        self.assertEqual(job["revision"], revision)

        self.assertEqual(
            self.pdfs[job["pdf_id"]]["page_id"],
            self.page_id,
        )

    def test_ordinary_article(self):
        self.assert_success(
            self.save_article("<p>Ordinary article</p>")
        )

        self.assertEqual(self.saved_updates, [])
        self.assertEqual(self.pdf_updates, [])

        self.assertEqual(len(self.sql_calls), 2)

    def test_ordinary_pdf(self):
        pdf_id = self.add_pdf()

        self.assert_success(
            self.save_article(self.pdf_html(pdf_id))
        )

        self.assertEqual(
            self.pdfs[pdf_id]["page_id"],
            self.page_id,
        )

        self.assertEqual(self.pdf_updates, [pdf_id])
        self.assertEqual(self.saved_updates, [])

    def test_single_import(self):
        import_id, pdf_id, _, html = self.add_import()

        self.assert_success(
            self.save_article(html, {import_id: 3})
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.saved_updates,
            [import_id],
        )

        self.assertEqual(self.pdf_updates, [pdf_id])

    def test_multiple_imports(self):
        first, pdf1, _, html1 = self.add_import()
        second, pdf2, _, html2 = self.add_import(
            revision=7,
        )

        self.assert_success(
            self.save_article(
                html2 + html1,
                {second: 7, first: 3},
            )
        )

        self.assert_import_saved(first, 4)
        self.assert_import_saved(second, 8)

        self.assertEqual(
            self.saved_updates,
            sorted([first, second]),
        )

        self.assertEqual(
            self.pdf_updates,
            sorted([pdf1, pdf2]),
        )

    def test_import_with_image(self):
        import_id, _, image_id, html = self.add_import(
            with_image=True,
        )

        original_image = dict(self.images[image_id])

        self.assert_success(
            self.save_article(html, {import_id: 3})
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.images[image_id],
            original_image,
        )

        saved_html = self.binding.call_args.args[4]

        self.assertIn(
            f"/api/pdf-images/{image_id}",
            saved_html,
        )

    def test_image_removed_before_save(self):
        import_id, pdf_id, image_id, _ = self.add_import(
            with_image=True,
        )

        original_image = dict(self.images[image_id])

        self.assert_success(
            self.save_article(
                self.pdf_html(pdf_id),
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.images[image_id],
            original_image,
        )

        saved_html = self.binding.call_args.args[4]

        self.assertNotIn(
            f"/api/pdf-images/{image_id}",
            saved_html,
        )


    def assert_rejected(
        self,
        html,
        revisions,
        expected_status,
        expected_error=None,
    ):
        from copy import deepcopy

        before = deepcopy(
            (self.imports, self.pdfs, self.images)
        )

        status, body = self.save_article(
            html,
            revisions,
        )

        self.assertEqual(
            status.split()[0],
            str(expected_status),
            body,
        )

        self.assertIn("error", body)

        if expected_error is not None:
            self.assertEqual(
                body["error"],
                expected_error,
            )

        if expected_status == 409:
            self.assertEqual(
                body.get("code"),
                "pdf_import_conflict",
            )

            self.assertEqual(
                body["error"],
                "PDF import has changed or is unavailable",
            )
        else:
            self.assertNotIn("code", body)

        self.binding.assert_called_once()

        self.assert_rolled_back()

        self.audit.assert_not_called()

        self.assertEqual(self.saved_updates, [])
        self.assertEqual(self.pdf_updates, [])

        self.assertEqual(
            (self.imports, self.pdfs, self.images),
            before,
        )

        self.assertFalse(
            any(
                sql.startswith("UPDATE pdf_imports")
                or sql.startswith("UPDATE pdf_uploads")
                for _, sql, _ in self.sql_calls
            )
        )

        self.traceback.assert_not_called()

    def test_foreign_import_owner(self):
        import_id, pdf_id, _, html = self.add_import()

        self.pdfs[pdf_id]["uploaded_by"] = str(
            uuid.uuid4()
        )

        self.assert_rejected(
            html,
            {import_id: 3},
            403,
            "Import ownership mismatch",
        )

    def test_foreign_import_space(self):
        import_id, _, _, html = self.add_import()

        self.imports[import_id]["space_id"] = str(
            uuid.uuid4()
        )

        self.assert_rejected(
            html,
            {import_id: 3},
            403,
            "Import belongs to another space",
        )

    def test_page_write_access_denied(self):
        import_id, _, _, html = self.add_import()

        self.page_access.return_value = False

        self.assert_rejected(
            html,
            {import_id: 3},
            403,
            "Page access denied",
        )

    def test_foreign_ordinary_pdf(self):
        pdf_id = self.add_pdf()

        self.pdfs[pdf_id]["uploaded_by"] = str(
            uuid.uuid4()
        )

        self.assert_rejected(
            self.pdf_html(pdf_id),
            {},
            403,
            "PDF ownership mismatch",
        )

    def test_unknown_pdf(self):
        pdf_id = str(uuid.uuid4())

        self.assert_rejected(
            self.pdf_html(pdf_id),
            {},
            403,
            "PDF reference not found",
        )

    def test_expired_ready_import(self):
        import_id, _, _, html = self.add_import()

        self.imports[import_id]["expired"] = True

        self.assert_rejected(
            html,
            {import_id: 3},
            409,
        )

    def test_cancelled_import(self):
        import_id, _, _, html = self.add_import()

        self.imports[import_id]["status"] = "cancelled"

        self.assert_rejected(
            html,
            {import_id: 3},
            409,
        )

    def test_processing_import(self):
        import_id, _, _, html = self.add_import()

        self.imports[import_id]["status"] = "processing"

        self.assert_rejected(
            html,
            {import_id: 3},
            409,
        )

    def test_queued_import(self):
        import_id, _, _, html = self.add_import()

        self.imports[import_id]["status"] = "queued"

        self.assert_rejected(
            html,
            {import_id: 3},
            409,
        )

    def test_failed_import(self):
        import_id, _, _, html = self.add_import()

        self.imports[import_id]["status"] = "failed"

        self.assert_rejected(
            html,
            {import_id: 3},
            409,
        )

    def test_saved_import_from_another_page(self):
        import_id, pdf_id, _, html = self.add_import()

        self.imports[import_id]["status"] = "saved"
        self.imports[import_id]["revision"] = 4

        self.pdfs[pdf_id]["page_id"] = str(
            uuid.uuid4()
        )

        self.assert_rejected(
            html,
            {},
            403,
            "Import belongs to another page",
        )

    def test_image_without_original_pdf(self):
        import_id, _, image_id, _ = self.add_import(
            with_image=True,
        )

        self.assert_rejected(
            self.image_html(image_id),
            {import_id: 3},
            400,
            "Original PDF attachment required",
        )

    def test_unknown_image(self):
        import_id, _, _, html = self.add_import()

        unknown_image = str(uuid.uuid4())

        self.assert_rejected(
            html + self.image_html(unknown_image),
            {import_id: 3},
            403,
            "Image reference not found",
        )

    def test_image_excluded_from_preview(self):
        import_id, pdf_id, _, html = self.add_import(
            with_image=True,
        )

        self.imports[import_id]["preview_html"] = (
            self.pdf_html(pdf_id)
        )

        self.assert_rejected(
            html,
            {import_id: 3},
            403,
            "Image is not present in current preview",
        )

    def test_stale_owned_preview_wins_over_removed_image_metadata(self):
        import_id, pdf_id, image_id, html = self.add_import(with_image=True)
        self.imports[import_id]['preview_html'] = self.pdf_html(pdf_id)
        del self.images[image_id]
        self.assert_rejected(html, {import_id: 2}, 409)

    def test_missing_import_revision(self):
        _, _, _, html = self.add_import()

        self.assert_rejected(
            html,
            None,
            409,
        )

    def test_extra_import_revision(self):
        import_id, _, _, html = self.add_import()

        self.assert_rejected(
            html,
            {
                import_id: 3,
                str(uuid.uuid4()): 1,
            },
            409,
        )

    def test_stale_import_revision(self):
        import_id, _, _, html = self.add_import()

        self.assert_rejected(
            html,
            {import_id: 2},
            409,
        )

    def test_future_import_revision(self):
        import_id, _, _, html = self.add_import()

        self.assert_rejected(
            html,
            {import_id: 4},
            409,
        )

    def test_multiple_imports_one_foreign(self):
        first = "00000000-0000-4000-8000-000000000001"
        second = "00000000-0000-4000-8000-000000000002"

        _, _, _, html1 = self.add_import(
            import_id=first,
        )

        _, pdf2, _, html2 = self.add_import(
            import_id=second,
        )

        self.pdfs[pdf2]["uploaded_by"] = str(
            uuid.uuid4()
        )

        self.assert_rejected(
            html1 + html2,
            {first: 2, second: 2},
            403,
            "Import ownership mismatch",
        )

    def test_multiple_imports_one_stale(self):
        first = "00000000-0000-4000-8000-000000000001"
        second = "00000000-0000-4000-8000-000000000002"

        _, _, _, html1 = self.add_import(
            import_id=first,
        )

        _, _, _, html2 = self.add_import(
            import_id=second,
            revision=7,
        )

        self.assert_rejected(
            html1 + html2,
            {first: 3, second: 6},
            409,
        )


    def enable_real_video_binding(self):
        from app import video_links

        self.videos = {}
        self.video_updates = []

        previous_query = self.query.side_effect
        previous_execute = self.execute.side_effect

        def query_with_videos(
            sql,
            params=(),
            one=False,
            conn=None,
        ):
            normalized = " ".join(sql.split())

            if (
                normalized.startswith(
                    "SELECT id, uploaded_by, page_id"
                )
                and "FROM video_uploads" in normalized
            ):
                self.assertIs(conn, self.connection)

                self.assertIn(
                    "ORDER BY id FOR UPDATE",
                    normalized,
                )

                self.assertEqual(
                    list(params[0]),
                    sorted(set(params[0])),
                )

                self.sql_calls.append(
                    ("query", normalized, params)
                )

                return [
                    dict(self.videos[video_id])
                    for video_id in params[0]
                    if video_id in self.videos
                ]

            return previous_query(
                sql,
                params,
                one=one,
                conn=conn,
            )

        def execute_with_videos(
            sql,
            params=(),
            conn=None,
        ):
            normalized = " ".join(sql.split())

            if normalized.startswith(
                "UPDATE video_uploads SET page_id"
            ):
                self.assertIs(conn, self.connection)

                self.sql_calls.append(
                    ("execute", normalized, params)
                )

                page_id, video_ids = params

                self.assertEqual(
                    list(video_ids),
                    sorted(set(video_ids)),
                )

                count = 0

                for video_id in video_ids:
                    video = self.videos[video_id]

                    if video["page_id"] is None:
                        video["page_id"] = page_id

                        self.video_updates.append(
                            video_id
                        )

                        count += 1

                return count

            return previous_execute(
                sql,
                params,
                conn=conn,
            )

        self.query.side_effect = query_with_videos
        self.execute.side_effect = execute_with_videos

        # The original HTTP infrastructure already patches
        # bind_page_videos. Replace its side effect rather
        # than adding another mock around the handler.
        mocked_video = pages.video_links.bind_page_videos

        # Recover the real implementation from the module
        # source in an isolated namespace.
        import inspect
        from pathlib import Path

        module_path = Path(
            inspect.getfile(video_links)
        )

        namespace = {
            "__name__": video_links.__name__,
            "__package__": video_links.__package__,
        }

        exec(
            compile(
                module_path.read_text(encoding="utf-8"),
                str(module_path),
                "exec",
            ),
            namespace,
        )

        real_video = namespace["bind_page_videos"]

        previous_video = mocked_video.side_effect

        def invoke_video(*args, **kwargs):
            # Preserve the existing HTTP event tracking.
            if callable(previous_video):
                previous_video(*args, **kwargs)
            else:
                self.events.append("video")

            return real_video(*args, **kwargs)

        mocked_video.side_effect = invoke_video

        self.real_video_mock = mocked_video

    def add_video(self, uploaded_by=None):
        video_id = str(uuid.uuid4())

        self.videos[video_id] = {
            "id": video_id,
            "uploaded_by": (
                self.user_id
                if uploaded_by is None
                else uploaded_by
            ),
            "page_id": None,
        }

        return video_id

    def video_html(self, video_id):
        return (
            f'<video src="/api/videos/{video_id}" '
            'controls></video>'
        )

    def assert_video_saved(self, video_id):
        self.assertEqual(
            self.videos[video_id]["page_id"],
            self.page_id,
        )

        self.assertIn(
            video_id,
            self.video_updates,
        )

    def assert_video_precedes_pdf(self):
        video_positions = [
            index
            for index, (_, sql, _) in enumerate(
                self.sql_calls
            )
            if sql.startswith(
                "UPDATE video_uploads SET page_id"
            )
        ]

        pdf_positions = [
            index
            for index, (_, sql, _) in enumerate(
                self.sql_calls
            )
            if sql.startswith(
                "UPDATE pdf_uploads SET page_id"
            )
        ]

        self.assertTrue(video_positions)
        self.assertTrue(pdf_positions)

        self.assertLess(
            max(video_positions),
            min(pdf_positions),
        )

    def assert_video_success(self, response):
        status, body = response

        self.assertEqual(status.split()[0], "200", body)
        self.assertEqual(body, {"id": self.page_id, "current_version": 1})

        self.real_video_mock.assert_called_once()
        self.binding.assert_called_once()
        self.audit.assert_called_once()

        self.assertEqual(
            self.events,
            [
                "video",
                "binding",
                "audit",
                "commit",
                "close",
                "response",
            ],
        )

        self.connection.commit.assert_called_once()
        self.connection.rollback.assert_not_called()
        self.connection.close.assert_called_once()

    def assert_video_rejection_rollback(self):
        self.real_video_mock.assert_called_once()

        self.binding.assert_not_called()
        self.audit.assert_not_called()

        self.assertEqual(
            self.events,
            [
                "video",
                "rollback",
                "close",
                "response",
            ],
        )

        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once()
        self.connection.close.assert_called_once()

    def test_import_and_ordinary_pdf(self):
        import_id, original_pdf, _, html = (
            self.add_import()
        )

        ordinary_pdf = self.add_pdf()

        self.assert_success(
            self.save_article(
                html + self.pdf_html(ordinary_pdf),
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.pdf_updates,
            sorted([original_pdf, ordinary_pdf]),
        )

        self.assertEqual(
            self.pdfs[ordinary_pdf]["page_id"],
            self.page_id,
        )

    def test_multiple_imports_and_ordinary_pdfs(self):
        first, pdf1, _, html1 = self.add_import()

        second, pdf2, _, html2 = self.add_import(
            revision=7,
        )

        pdf3 = self.add_pdf()
        pdf4 = self.add_pdf()

        self.assert_success(
            self.save_article(
                self.pdf_html(pdf4)
                + html2
                + self.pdf_html(pdf3)
                + html1,
                {second: 7, first: 3},
            )
        )

        self.assert_import_saved(first, 4)
        self.assert_import_saved(second, 8)

        self.assertEqual(
            self.saved_updates,
            sorted([first, second]),
        )

        self.assertEqual(
            self.pdf_updates,
            sorted([pdf1, pdf2, pdf3, pdf4]),
        )

        for pdf_id in (pdf1, pdf2, pdf3, pdf4):
            self.assertEqual(
                self.pdfs[pdf_id]["page_id"],
                self.page_id,
            )

    def test_duplicate_pdf_references(self):
        import_id, pdf_id, _, html = self.add_import()

        self.assert_success(
            self.save_article(
                html + html + html,
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.pdf_updates,
            [pdf_id],
        )

        self.assertEqual(
            self.saved_updates,
            [import_id],
        )

    def test_duplicate_image_references(self):
        import_id, pdf_id, image_id, html = (
            self.add_import(with_image=True)
        )

        original_image = dict(self.images[image_id])

        self.assert_success(
            self.save_article(
                html
                + self.image_html(image_id)
                + self.image_html(image_id),
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.pdf_updates,
            [pdf_id],
        )

        self.assertEqual(
            self.saved_updates,
            [import_id],
        )

        self.assertEqual(
            self.images[image_id],
            original_image,
        )

        saved_html = self.binding.call_args.args[4]

        self.assertEqual(
            saved_html.count(
                f"/api/pdf-images/{image_id}"
            ),
            3,
        )

    def test_import_and_video(self):
        self.enable_real_video_binding()

        import_id, _, _, html = self.add_import()

        video_id = self.add_video()

        self.assert_video_success(
            self.save_article(
                html + self.video_html(video_id),
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)
        self.assert_video_saved(video_id)

        self.assertEqual(
            self.video_updates,
            [video_id],
        )

        self.assert_video_precedes_pdf()

    def test_ordinary_pdf_and_video(self):
        self.enable_real_video_binding()

        pdf_id = self.add_pdf()
        video_id = self.add_video()

        self.assert_video_success(
            self.save_article(
                self.pdf_html(pdf_id)
                + self.video_html(video_id),
            )
        )

        self.assertEqual(
            self.pdf_updates,
            [pdf_id],
        )

        self.assertEqual(
            self.saved_updates,
            [],
        )

        self.assert_video_saved(video_id)
        self.assert_video_precedes_pdf()

    def test_import_pdf_image_and_video(self):
        self.enable_real_video_binding()

        import_id, original_pdf, image_id, html = (
            self.add_import(with_image=True)
        )

        ordinary_pdf = self.add_pdf()
        video_id = self.add_video()

        original_image = dict(self.images[image_id])

        self.assert_video_success(
            self.save_article(
                html
                + self.pdf_html(ordinary_pdf)
                + self.video_html(video_id)
                + self.video_html(video_id),
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)

        self.assertEqual(
            self.pdf_updates,
            sorted([original_pdf, ordinary_pdf]),
        )

        self.assertEqual(
            self.video_updates,
            [video_id],
        )

        self.assertEqual(
            self.images[image_id],
            original_image,
        )

        self.assert_video_saved(video_id)
        self.assert_video_precedes_pdf()

    def test_import_with_foreign_ordinary_pdf(self):
        import_id, _, _, html = self.add_import()

        ordinary_pdf = self.add_pdf()

        self.pdfs[ordinary_pdf]["uploaded_by"] = str(
            uuid.uuid4()
        )

        self.assert_rejected(
            html + self.pdf_html(ordinary_pdf),
            {import_id: 3},
            403,
            "PDF ownership mismatch",
        )

    def test_import_with_text_table_and_image(self):
        import_id, _, image_id, html = (
            self.add_import(with_image=True)
        )

        table = (
            "<table><tbody><tr>"
            "<td>Parameter</td><td>Value</td>"
            "</tr></tbody></table>"
        )

        self.assert_success(
            self.save_article(
                "<h2>Imported article</h2>"
                "<p>Article description</p>"
                + table
                + html,
                {import_id: 3},
            )
        )

        self.assert_import_saved(import_id)

        saved_html = self.binding.call_args.args[4]

        self.assertIn(
            "<h2>Imported article</h2>",
            saved_html,
        )

        self.assertIn(
            "<p>Article description</p>",
            saved_html,
        )

        self.assertIn(table, saved_html)

        self.assertIn(
            f"/api/pdf-images/{image_id}",
            saved_html,
        )

        # The article revision must receive the same
        # sanitized HTML as the attachment binder.
        import json

        revisions = [
            params
            for kind, sql, params in self.sql_calls
            if kind == "execute"
            and sql.startswith(
                "INSERT INTO page_revisions("
            )
        ]

        self.assertEqual(len(revisions), 1)

        stored_content = json.loads(revisions[0][2])

        self.assertEqual(
            stored_content["html"],
            saved_html,
        )

    def test_foreign_video_prevents_pdf_binding(self):
        from copy import deepcopy

        self.enable_real_video_binding()

        import_id, _, _, html = self.add_import()

        video_id = self.add_video(
            uploaded_by=str(uuid.uuid4()),
        )

        before = deepcopy(
            (
                self.imports,
                self.pdfs,
                self.images,
                self.videos,
            )
        )

        status, body = self.save_article(
            html + self.video_html(video_id),
            {import_id: 3},
        )

        self.assertEqual(
            status.split()[0],
            "403",
            body,
        )

        self.assertEqual(
            body["error"],
            "Video ownership mismatch",
        )

        self.real_video_mock.assert_called_once()

        self.binding.assert_not_called()
        self.audit.assert_not_called()

        self.assert_video_rejection_rollback()

        self.assertEqual(self.saved_updates, [])
        self.assertEqual(self.pdf_updates, [])
        self.assertEqual(self.video_updates, [])

        self.assertEqual(
            (
                self.imports,
                self.pdfs,
                self.images,
                self.videos,
            ),
            before,
        )

        self.traceback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
