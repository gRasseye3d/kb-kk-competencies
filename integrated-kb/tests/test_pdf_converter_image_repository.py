"""Authorization tests for imported PDF images."""

import unittest

from unittest.mock import patch
from uuid import uuid4

from app import pdf_image_repository as repo


class PDFImageRepositoryTests(unittest.TestCase):

    def setUp(self):

        self.image_id = str(uuid4())
        self.owner_id = str(uuid4())
        self.space_id = str(uuid4())
        self.page_id = str(uuid4())

        self.user = {
            "user_id": self.owner_id,
            "roles": [],
        }

        self.url = "/api/pdf-images/" + self.image_id

        self.conn = object()

        self.image = {
            "id": self.image_id,
            "import_id": str(uuid4()),
            "pdf_id": str(uuid4()),
            "storage_name": (
                self.image_id.replace("-", "") + ".png"
            ),
            "media_type": "image/png",
            "width": 800,
            "height": 600,
            "byte_size": 1000,
            "checksum_sha256": "a" * 64,
            "space_id": self.space_id,
            "status": "ready",
            "preview_html": (
                f'<img src="{self.url}" alt="Test">'
            ),
            "expired": False,
            "uploaded_by": self.owner_id,
            "page_id": None,
        }

        self.page = {
            "id": self.page_id,
            "space_id": self.space_id,
        }

        self.get_image = self.start_patch(
            patch.object(
                repo,
                "get_image",
                return_value=self.image,
            )
        )

        self.space_access = self.start_patch(
            patch.object(
                repo.access,
                "space",
                return_value=True,
            )
        )

        self.page_access = self.start_patch(
            patch.object(
                repo.access,
                "page",
                return_value=True,
            )
        )

        self.query = self.start_patch(
            patch.object(
                repo.db,
                "query",
                return_value=self.page,
            )
        )

    def start_patch(self, patcher):

        result = patcher.start()
        self.addCleanup(patcher.stop)

        return result

    def accessible(self, user=None):

        return repo.get_accessible_image(
            self.user if user is None else user,
            self.image_id,
            conn=self.conn,
        )

    def make_saved(self):

        self.image.update({
            "status": "saved",
            "page_id": self.page_id,
            "preview_html": None,
        })

    def test_ready_owner_allowed(self):

        result = self.accessible()

        self.assertIsNotNone(result)
        self.assertEqual(result["id"], self.image_id)

        self.space_access.assert_called_once_with(
            self.user,
            self.space_id,
            write=True,
            conn=self.conn,
        )

        self.page_access.assert_not_called()

    def test_only_file_metadata_returned(self):

        result = self.accessible()

        self.assertEqual(
            set(result),
            {
                "id",
                "storage_name",
                "media_type",
                "width",
                "height",
                "byte_size",
                "checksum_sha256",
            },
        )

    def test_anonymous_denied(self):

        result = repo.get_accessible_image(
            None,
            self.image_id,
            conn=self.conn,
        )

        self.assertIsNone(result)
        self.get_image.assert_not_called()

    def test_invalid_image_uuid(self):

        result = repo.get_accessible_image(
            self.user,
            "invalid",
            conn=self.conn,
        )

        self.assertIsNone(result)
        self.get_image.assert_not_called()

    def test_invalid_user_uuid(self):

        self.user["user_id"] = "invalid"

        self.assertIsNone(self.accessible())
        self.get_image.assert_not_called()

    def test_missing_image(self):

        self.get_image.return_value = None

        self.assertIsNone(self.accessible())

    def test_foreign_ready_import_denied(self):

        foreign = {
            "user_id": str(uuid4()),
            "roles": [],
        }

        self.assertIsNone(self.accessible(foreign))

    def test_ready_without_write_permission(self):

        self.space_access.return_value = False

        self.assertIsNone(self.accessible())

    def test_expired_ready_import(self):

        self.image["expired"] = True

        self.assertIsNone(self.accessible())

    def test_ready_with_page_binding_denied(self):

        self.image["page_id"] = self.page_id

        self.assertIsNone(self.accessible())

    def test_excluded_image_denied(self):

        self.image["preview_html"] = (
            "<p>Recognized text.</p>"
        )

        self.assertIsNone(self.accessible())

    def test_url_in_text_is_not_image_reference(self):

        self.image["preview_html"] = (
            f"<p>{self.url}</p>"
        )

        self.assertIsNone(self.accessible())

    def test_url_in_link_is_not_image_reference(self):

        self.image["preview_html"] = (
            f'<a href="{self.url}">Image</a>'
        )

        self.assertIsNone(self.accessible())

    def test_duplicate_src_attributes_denied(self):

        self.image["preview_html"] = (
            f'<img src="{self.url}" src="{self.url}">'
        )

        self.assertIsNone(self.accessible())

    def test_missing_preview_denied(self):

        for html in (None, "", 123):

            with self.subTest(html=html):

                self.image["preview_html"] = html

                self.assertIsNone(self.accessible())

    def test_unavailable_statuses_denied(self):

        for status in (
            "queued",
            "processing",
            "failed",
            "cancelled",
            "expired",
            "unknown",
        ):

            with self.subTest(status=status):

                self.image["status"] = status

                self.assertIsNone(self.accessible())

    def test_saved_page_access_allowed(self):

        self.make_saved()

        self.assertIsNotNone(self.accessible())

        self.page_access.assert_called_once_with(
            self.user,
            self.page,
            conn=self.conn,
        )

        self.space_access.assert_not_called()

    def test_saved_foreign_reader_allowed(self):

        self.make_saved()

        foreign = {
            "user_id": str(uuid4()),
            "roles": [],
        }

        self.assertIsNotNone(
            self.accessible(foreign)
        )

    def test_saved_owner_cannot_bypass_page_access(self):

        self.make_saved()

        self.page_access.return_value = False

        self.assertIsNone(self.accessible())

    def test_saved_expiration_ignored(self):

        self.make_saved()

        self.image["expired"] = True

        self.assertIsNotNone(self.accessible())

    def test_saved_without_page_denied(self):

        self.make_saved()

        self.image["page_id"] = None

        self.assertIsNone(self.accessible())

    def test_saved_missing_page_denied(self):

        self.make_saved()

        self.query.return_value = None

        self.assertIsNone(self.accessible())

    def test_saved_space_mismatch_denied(self):

        self.make_saved()

        self.page["space_id"] = str(uuid4())

        self.assertIsNone(self.accessible())

        self.page_access.assert_not_called()


class PDFImageMetadataTests(unittest.TestCase):

    def test_parameterized_metadata_query(self):

        image_id = str(uuid4())
        conn = object()

        expected = {"id": image_id}

        with patch.object(
            repo.db,
            "query",
            return_value=expected,
        ) as query:

            result = repo.get_image(
                image_id,
                conn=conn,
            )

        self.assertEqual(result, expected)

        query.assert_called_once_with(
            repo.IMAGE_SELECT + " WHERE img.id = %s",
            (image_id,),
            one=True,
            conn=conn,
        )

    def test_invalid_uuid_rejected_before_query(self):

        with patch.object(
            repo.db,
            "query",
        ) as query:

            with self.assertRaises(ValueError):

                repo.get_image("invalid")

            query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
