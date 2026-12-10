import unittest

from types import SimpleNamespace

from app.content import clean
from app.pdf_links import extract_pdf_ids

from app.pdf_converter.article_attachment import (
    normalize_pdf_id,
    render_pdf_attachment,
    compose_article_with_attachment,
)


class ArticleAttachmentTests(unittest.TestCase):

    def setUp(self):
        self.pdf_id = (
            "49e324b7-a14e-48f0-bed6-1fdfe04ecfc3"
        )

        self.original = SimpleNamespace(
            title="Test article",
            filename="original.pdf",
            page_count=3,
            html="<h1>Title</h1>\n<p>Article text</p>",
            warnings=["Test warning"],
        )

    def compose(self):
        return compose_article_with_attachment(
            self.original,
            self.pdf_id,
        )

    def test_valid_uuid(self):
        self.assertEqual(
            normalize_pdf_id(self.pdf_id),
            self.pdf_id,
        )

    def test_uppercase_uuid(self):
        self.assertEqual(
            normalize_pdf_id(self.pdf_id.upper()),
            self.pdf_id,
        )

    def test_invalid_uuid(self):
        for value in (
            "",
            None,
            123,
            "invalid",
            "../original.pdf",
            "https://example.com/file.pdf",
            self.pdf_id.replace("-", ""),
            self.pdf_id + '" onclick="alert(1)',
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    normalize_pdf_id(value)

    def test_marker_format(self):
        self.assertEqual(
            render_pdf_attachment(self.pdf_id),
            f'<div data-pdf-id="{self.pdf_id}"></div>',
        )

    def test_original_content_preserved(self):
        self.assertTrue(
            self.compose().html.startswith(
                self.original.html
            )
        )

    def test_attachment_at_end(self):
        self.assertTrue(
            self.compose().html.endswith(
                render_pdf_attachment(self.pdf_id)
            )
        )

    def test_single_pdf_reference(self):
        self.assertEqual(
            extract_pdf_ids(self.compose().html),
            {self.pdf_id},
        )

    def test_title_preserved(self):
        self.assertEqual(
            self.compose().title,
            self.original.title,
        )

    def test_filename_preserved(self):
        self.assertEqual(
            self.compose().filename,
            self.original.filename,
        )

    def test_page_count_preserved(self):
        self.assertEqual(
            self.compose().page_count,
            self.original.page_count,
        )

    def test_warnings_preserved(self):
        self.assertEqual(
            self.compose().warnings,
            tuple(self.original.warnings),
        )

    def test_original_unchanged(self):
        before = vars(self.original).copy()
        self.compose()
        self.assertEqual(
            vars(self.original),
            before,
        )

    def test_duplicate_attachment(self):
        self.original.html = self.compose().html

        with self.assertRaises(ValueError):
            self.compose()

    def test_existing_different_attachment(self):
        self.original.html += render_pdf_attachment(
            "12345678-1234-1234-1234-123456789abc"
        )

        with self.assertRaises(ValueError):
            self.compose()

    def test_sanitizer_preserves_marker(self):
        self.assertEqual(
            extract_pdf_ids(
                clean(self.compose().html)
            ),
            {self.pdf_id},
        )

    def test_sanitizer_preserves_text(self):
        self.assertIn(
            "<p>Article text</p>",
            clean(self.compose().html),
        )

    def test_sanitizer_idempotence(self):
        html = clean(self.compose().html)
        self.assertEqual(clean(html), html)

    def test_empty_article(self):
        self.original.html = ""

        self.assertEqual(
            self.compose().html,
            render_pdf_attachment(self.pdf_id),
        )

    def test_trailing_whitespace(self):
        self.original.html += "\n\n   "

        self.assertEqual(
            self.compose().html,
            self.original.html.rstrip()
            + "\n"
            + render_pdf_attachment(self.pdf_id),
        )


if __name__ == "__main__":
    unittest.main()
