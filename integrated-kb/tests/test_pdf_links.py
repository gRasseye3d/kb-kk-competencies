"""Isolated tests for PDF-to-page binding."""

import unittest
import uuid
from unittest.mock import patch

from app import pdf_links


PDF_ID = str(uuid.uuid4())
PAGE_ID = str(uuid.uuid4())
OTHER_PAGE_ID = str(uuid.uuid4())
USER_ID = str(uuid.uuid4())
OTHER_USER_ID = str(uuid.uuid4())


def pdf_marker(pdf_id):
    return f'<div data-pdf-id="{pdf_id}"></div>'


class PdfLinksTests(unittest.TestCase):

    def test_extract_valid_pdf(self):
        self.assertEqual(
            pdf_links.extract_pdf_ids(pdf_marker(PDF_ID)),
            {PDF_ID},
        )

    def test_duplicate_references(self):
        html = pdf_marker(PDF_ID) + pdf_marker(PDF_ID)
        self.assertEqual(
            pdf_links.extract_pdf_ids(html),
            {PDF_ID},
        )

    def test_invalid_uuid_rejected(self):
        with self.assertRaises(ValueError):
            pdf_links.extract_pdf_ids(
                pdf_marker("not-a-valid-uuid")
            )

    def test_non_pdf_iframe_ignored(self):
        self.assertEqual(
            pdf_links.extract_pdf_ids(
                '<iframe src="https://example.com"></iframe>'
            ),
            set(),
        )

    @patch.object(pdf_links.db, "execute")
    @patch.object(pdf_links.db, "query")
    def test_owner_can_bind_new_pdf(self, query, execute):
        query.return_value = [{
            "id": PDF_ID,
            "uploaded_by": USER_ID,
            "page_id": None,
        }]

        pdf_links.bind_page_pdfs(
            object(), PAGE_ID, USER_ID, pdf_marker(PDF_ID)
        )

        execute.assert_called_once()

    @patch.object(pdf_links.db, "execute")
    @patch.object(pdf_links.db, "query")
    def test_other_user_cannot_bind_pdf(self, query, execute):
        query.return_value = [{
            "id": PDF_ID,
            "uploaded_by": OTHER_USER_ID,
            "page_id": None,
        }]

        with self.assertRaises(PermissionError):
            pdf_links.bind_page_pdfs(
                object(), PAGE_ID, USER_ID, pdf_marker(PDF_ID)
            )

        execute.assert_not_called()

    @patch.object(pdf_links.db, "execute")
    @patch.object(pdf_links.db, "query")
    def test_pdf_cannot_move_between_pages(self, query, execute):
        query.return_value = [{
            "id": PDF_ID,
            "uploaded_by": USER_ID,
            "page_id": OTHER_PAGE_ID,
        }]

        with self.assertRaises(PermissionError):
            pdf_links.bind_page_pdfs(
                object(), PAGE_ID, USER_ID, pdf_marker(PDF_ID)
            )

        execute.assert_not_called()

    @patch.object(pdf_links.db, "execute")
    @patch.object(pdf_links.db, "query")
    def test_existing_page_binding_allowed(self, query, execute):
        query.return_value = [{
            "id": PDF_ID,
            "uploaded_by": OTHER_USER_ID,
            "page_id": PAGE_ID,
        }]

        pdf_links.bind_page_pdfs(
            object(), PAGE_ID, USER_ID, pdf_marker(PDF_ID)
        )

        execute.assert_called_once()

    @patch.object(pdf_links.db, "execute")
    @patch.object(pdf_links.db, "query")
    def test_missing_pdf_rejected(self, query, execute):
        query.return_value = []

        with self.assertRaises(PermissionError):
            pdf_links.bind_page_pdfs(
                object(), PAGE_ID, USER_ID, pdf_marker(PDF_ID)
            )

        execute.assert_not_called()

    @patch.object(pdf_links.db, "execute")
    @patch.object(pdf_links.db, "query")
    def test_no_pdf_no_database_calls(self, query, execute):
        pdf_links.bind_page_pdfs(
            object(), PAGE_ID, USER_ID, "<p>Hello</p>"
        )

        query.assert_not_called()
        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
