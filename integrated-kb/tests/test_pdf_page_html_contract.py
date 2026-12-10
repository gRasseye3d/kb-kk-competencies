"""Compatibility contract for sanitized article references."""

import unittest

from app import content
from app.pdf_links import extract_pdf_ids
from app.pdf_image_references import extract_pdf_image_ids
from app.video_links import extract_video_ids


PDF_ID = "550e8400-e29b-41d4-a716-446655440000"
IMAGE_ID = "550e8400-e29b-41d4-a716-446655440001"
VIDEO_ID = "550e8400-e29b-41d4-a716-446655440002"

PDF_HTML = f'<div data-pdf-id="{PDF_ID}"></div>'
IMAGE_URL = f"/api/pdf-images/{IMAGE_ID}"
IMAGE_HTML = f'<img src="{IMAGE_URL}">'
VIDEO_HTML = f'<video src="/api/videos/{VIDEO_ID}"></video>'


class PDFPageHTMLContractTests(unittest.TestCase):

    def assert_references(
        self,
        raw,
        pdfs=(),
        images=(),
        videos=(),
    ):
        cleaned = content.clean(raw)

        self.assertEqual(
            extract_pdf_ids(cleaned),
            set(pdfs),
        )

        self.assertEqual(
            extract_pdf_image_ids(cleaned),
            set(images),
        )

        self.assertEqual(
            extract_video_ids(cleaned),
            set(videos),
        )

        return cleaned

    def assert_invalid_image(self, raw):
        cleaned = content.clean(raw)

        with self.assertRaises(ValueError):
            extract_pdf_image_ids(cleaned)

    def test_empty_article(self):
        self.assertEqual(
            self.assert_references(""),
            "",
        )

    def test_ordinary_text(self):
        raw = "<h2>Article</h2><p>Ordinary content</p>"

        self.assertEqual(
            self.assert_references(raw),
            raw,
        )

    def test_table_preserved(self):
        raw = (
            "<table><tbody><tr><td>Value</td>"
            "</tr></tbody></table>"
        )

        self.assertEqual(
            self.assert_references(raw),
            raw,
        )

    def test_list_preserved(self):
        raw = "<ul><li>First</li><li>Second</li></ul>"

        self.assertEqual(
            self.assert_references(raw),
            raw,
        )

    def test_hyperlink_preserved(self):
        raw = '<a href="https://example.com">Link</a>'

        self.assertEqual(
            self.assert_references(raw),
            raw,
        )

    def test_ordinary_pdf_preserved(self):
        self.assertEqual(
            self.assert_references(
                PDF_HTML,
                pdfs=(PDF_ID,),
            ),
            PDF_HTML,
        )

    def test_pdf_with_text(self):
        self.assert_references(
            "<p>Article</p>" + PDF_HTML,
            pdfs=(PDF_ID,),
        )

    def test_duplicate_pdf_references(self):
        self.assert_references(
            PDF_HTML + PDF_HTML,
            pdfs=(PDF_ID,),
        )

    def test_uppercase_pdf_identifier(self):
        self.assert_references(
            f'<div data-pdf-id="{PDF_ID.upper()}"></div>',
            pdfs=(PDF_ID,),
        )

    def test_invalid_pdf_attribute_is_removed(self):
        raw = '<div data-pdf-id="invalid"></div>'

        with self.assertRaises(ValueError):
            extract_pdf_ids(raw)

        self.assertEqual(
            self.assert_references(raw),
            "<div></div>",
        )

    def test_duplicate_pdf_attributes_are_cleaned(self):
        raw = (
            f'<div data-pdf-id="{PDF_ID}" '
            f'data-pdf-id="{IMAGE_ID}"></div>'
        )

        with self.assertRaises(ValueError):
            extract_pdf_ids(raw)

        self.assertEqual(
            self.assert_references(
                raw,
                pdfs=(PDF_ID,),
            ),
            PDF_HTML,
        )

    def test_valid_image_preserved(self):
        self.assertEqual(
            self.assert_references(
                IMAGE_HTML,
                images=(IMAGE_ID,),
            ),
            IMAGE_HTML,
        )

    def test_pdf_and_image(self):
        self.assert_references(
            "<p>Article</p>" + IMAGE_HTML + PDF_HTML,
            pdfs=(PDF_ID,),
            images=(IMAGE_ID,),
        )

    def test_duplicate_image_references(self):
        self.assert_references(
            IMAGE_HTML + IMAGE_HTML,
            images=(IMAGE_ID,),
        )

    def test_uppercase_image_identifier_rejected(self):
        self.assert_invalid_image(
            f'<img src="/api/pdf-images/{IMAGE_ID.upper()}">'
        )

    def test_invalid_image_identifier_rejected(self):
        self.assert_invalid_image(
            '<img src="/api/pdf-images/invalid">'
        )

    def test_external_image_rejected(self):
        self.assert_invalid_image(
            '<img src="https://example.com/image.png">'
        )

    def test_image_without_source_rejected(self):
        self.assert_invalid_image(
            '<img alt="Image">'
        )

    def test_empty_image_source_rejected(self):
        self.assert_invalid_image(
            '<img src="">'
        )

    def test_data_image_rejected(self):
        self.assert_invalid_image(
            '<img src="data:image/png;base64,AAAA">'
        )

    def test_image_query_string_rejected(self):
        self.assert_invalid_image(
            f'<img src="{IMAGE_URL}?version=1">'
        )

    def test_image_fragment_rejected(self):
        self.assert_invalid_image(
            f'<img src="{IMAGE_URL}#image">'
        )

    def test_duplicate_image_sources_are_cleaned(self):
        raw = (
            f'<img src="{IMAGE_URL}" '
            'src="https://example.com/image.png">'
        )

        with self.assertRaises(ValueError):
            extract_pdf_image_ids(raw)

        self.assertEqual(
            self.assert_references(
                raw,
                images=(IMAGE_ID,),
            ),
            IMAGE_HTML,
        )

    def test_image_event_handler_is_removed(self):
        raw = (
            f'<img src="{IMAGE_URL}" '
            'onerror="alert(1)">'
        )

        self.assertEqual(
            self.assert_references(
                raw,
                images=(IMAGE_ID,),
            ),
            IMAGE_HTML,
        )

    def test_javascript_image_source_rejected(self):
        self.assert_invalid_image(
            '<img src="javascript:alert(1)">'
        )

    def test_script_element_is_removed(self):
        cleaned = self.assert_references(
            "<script>alert(1)</script><p>Text</p>"
        )

        self.assertNotIn("<script", cleaned)
        self.assertIn("<p>Text</p>", cleaned)

    def test_ordinary_video_preserved(self):
        self.assert_references(
            VIDEO_HTML,
            videos=(VIDEO_ID,),
        )

    def test_mixed_pdf_image_and_video(self):
        self.assert_references(
            PDF_HTML + IMAGE_HTML + VIDEO_HTML,
            pdfs=(PDF_ID,),
            images=(IMAGE_ID,),
            videos=(VIDEO_ID,),
        )

    def test_image_metadata_preserved(self):
        raw = (
            f'<img src="{IMAGE_URL}" '
            'alt="Diagram" width="800" height="600" '
            'loading="lazy">'
        )

        self.assertEqual(
            self.assert_references(
                raw,
                images=(IMAGE_ID,),
            ),
            raw,
        )

    def test_image_figure_and_caption_preserved(self):
        raw = (
            '<figure class="pdf-image">'
            + IMAGE_HTML
            + '<figcaption>Diagram</figcaption></figure>'
        )

        self.assertEqual(
            self.assert_references(
                raw,
                images=(IMAGE_ID,),
            ),
            raw,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
