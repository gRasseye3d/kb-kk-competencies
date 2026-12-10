"""Tests for protected PDF image references."""

import unittest

from app.pdf_image_references import extract_pdf_image_ids


class PDFImageReferenceTests(unittest.TestCase):

    FIRST = "12345678-abcd-4321-8765-123456789abc"
    SECOND = "abcdef12-3456-4321-8765-abcdef123456"

    def setUp(self):
        self.url = "/api/pdf-images/" + self.FIRST
        self.other = "/api/pdf-images/" + self.SECOND

    def test_empty_html(self):
        self.assertEqual(
            extract_pdf_image_ids(""),
            set(),
        )

    def test_article_without_images(self):
        self.assertEqual(
            extract_pdf_image_ids("<p>Article</p>"),
            set(),
        )

    def test_single_image(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<img src="{self.url}">'
            ),
            {self.FIRST},
        )

    def test_multiple_images(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<img src="{self.url}">'
                f'<img src="{self.other}">'
            ),
            {self.FIRST, self.SECOND},
        )

    def test_duplicate_references(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<img src="{self.url}">'
                f'<img src="{self.url}">'
            ),
            {self.FIRST},
        )

    def test_self_closing_image(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<img src="{self.url}" />'
            ),
            {self.FIRST},
        )

    def test_plain_text_ignored(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f"<p>{self.url}</p>"
            ),
            set(),
        )

    def test_hyperlink_ignored(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<a href="{self.url}">Link</a>'
            ),
            set(),
        )

    def test_comment_ignored(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<!-- <img src="{self.url}"> -->'
            ),
            set(),
        )

    def test_escaped_html_ignored(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'&lt;img src="{self.url}"&gt;'
            ),
            set(),
        )

    def test_uppercase_tag_and_attribute(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<IMG SRC="{self.url}">'
            ),
            {self.FIRST},
        )

    def test_single_quoted_source(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f"<img src='{self.url}'>"
            ),
            {self.FIRST},
        )

    def test_image_with_attributes(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<img alt="Example" width="320" '
                f'height="240" src="{self.url}" '
                f'loading="lazy">'
            ),
            {self.FIRST},
        )

    def test_nested_image(self):
        self.assertEqual(
            extract_pdf_image_ids(
                '<figure class="pdf-image">'
                f'<img src="{self.url}">'
                '<figcaption>Example</figcaption>'
                '</figure>'
            ),
            {self.FIRST},
        )

    def test_missing_source(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids("<img>")

    def test_empty_source(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids('<img src="">')

    def test_source_without_value(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids("<img src>")

    def test_duplicate_source(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids(
                f'<img src="{self.url}" '
                f'src="{self.other}">'
            )

    def test_duplicate_identical_source(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids(
                f'<img src="{self.url}" '
                f'src="{self.url}">'
            )

    def test_duplicate_source_mixed_case(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids(
                f'<img src="{self.url}" '
                f'SRC="{self.other}">'
            )

    def test_invalid_uuid(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids(
                '<img src="/api/pdf-images/invalid">'
            )

    def test_uppercase_uuid(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids(
                f'<img src="/api/pdf-images/'
                f'{self.FIRST.upper()}">'
            )

    def test_invalid_urls(self):
        sources = (
            "https://example.com/image.png",
            "images/test.png",
            "/api/pdf-images/../test.png",
            self.url + "?test=1",
            self.url + "#fragment",
            self.url + "/test",
            " " + self.url,
            self.url + " ",
            "data:image/png;base64,AAAA",
            "//example.com" + self.url,
            "https://localhost" + self.url,
            self.url + ".png",
            self.url.replace("-", "%2D"),
            self.url.replace("/api/", "/API/"),
        )

        for source in sources:
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    extract_pdf_image_ids(
                        f'<img src="{source}">'
                    )

    def test_invalid_input_types(self):
        for value in (None, 123, [], {}, b"<p>Text</p>"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    extract_pdf_image_ids(value)

    def test_mixed_valid_and_invalid_images(self):
        with self.assertRaises(ValueError):
            extract_pdf_image_ids(
                f'<img src="{self.url}">'
                '<img src="invalid">'
            )

    def test_pdf_attachment_not_image(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<div data-pdf-id="{self.FIRST}"></div>'
            ),
            set(),
        )

    def test_video_not_image(self):
        self.assertEqual(
            extract_pdf_image_ids(
                f'<video src="{self.url}"></video>'
            ),
            set(),
        )


if __name__ == "__main__":
    unittest.main()
