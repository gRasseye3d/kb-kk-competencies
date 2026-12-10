import unittest

from html import escape

from app.content import clean


URL = (
    "/api/pdf-images/"
    "12345678-1234-1234-1234-123456789abc"
)


class ImageSanitizerTests(unittest.TestCase):

    def test_valid_image(self):
        html = (
            '<figure class="pdf-image">'
            f'<img src="{URL}" '
            'alt="Screenshot" width="800" '
            'height="600" loading="lazy">'
            '<figcaption>Figure 1</figcaption>'
            '</figure>'
        )

        self.assertEqual(clean(html), html)

    def test_caption_above(self):
        html = (
            '<figure class="pdf-image">'
            '<figcaption>Figure 1</figcaption>'
            f'<img src="{URL}">'
            '</figure>'
        )

        self.assertEqual(clean(html), html)

    def test_caption_formatting(self):
        html = (
            '<figcaption>'
            '<strong>Figure 1</strong> — '
            '<em>Settings</em> '
            '<a href="https://example.com">Link</a>'
            '</figcaption>'
        )

        self.assertEqual(clean(html), html)

    def test_h4_preserved(self):
        self.assertEqual(
            clean("<h4>Heading</h4>"),
            "<h4>Heading</h4>",
        )

    def test_external_sources_removed(self):
        for url in (
            "https://example.com/image.png",
            "http://example.com/image.png",
            "//example.com/image.png",
        ):
            with self.subTest(url=url):
                self.assertNotIn(
                    "src=",
                    clean(f'<img src="{url}">'),
                )

    def test_unsafe_protocols_removed(self):
        for url in (
            "javascript:alert(1)",
            "data:image/png;base64,AAAA",
            "file:///etc/passwd",
            "blob:https://example.com/image",
        ):
            with self.subTest(url=url):
                self.assertNotIn(
                    "src=",
                    clean(f'<img src="{url}">'),
                )

    def test_local_preview_path_removed(self):
        html = (
            '<img src="images/'
            + "a" * 64
            + '.png">'
        )

        self.assertNotIn("src=", clean(html))

    def test_invalid_uuid_removed(self):
        self.assertNotIn(
            "src=",
            clean('<img src="/api/pdf-images/invalid">'),
        )

    def test_path_traversal_removed(self):
        for url in (
            "/api/pdf-images/../../etc/passwd",
            URL + "/../other",
            URL + "%2f..",
        ):
            with self.subTest(url=url):
                self.assertNotIn(
                    "src=",
                    clean(f'<img src="{url}">'),
                )

    def test_query_and_fragment_removed(self):
        for url in (
            URL + "?token=test",
            URL + "#fragment",
        ):
            with self.subTest(url=url):
                self.assertNotIn(
                    "src=",
                    clean(f'<img src="{url}">'),
                )

    def test_event_handlers_removed(self):
        html = (
            f'<img src="{URL}" '
            'onerror="alert(1)" '
            'onload="alert(2)">'
        )

        result = clean(html)

        self.assertNotIn("onerror", result)
        self.assertNotIn("onload", result)
        self.assertIn(f'src="{URL}"', result)

    def test_style_removed(self):
        result = clean(
            '<img style="position:fixed">'
        )

        self.assertNotIn("style=", result)

    def test_srcset_removed(self):
        result = clean(
            f'<img src="{URL}" '
            'srcset="https://example.com/a.png 2x">'
        )

        self.assertNotIn("srcset=", result)

    def test_invalid_dimensions_removed(self):
        for value in (
            "0", "-1", "4097", "100000",
            "100%", "800px", "1.5", "abc",
        ):
            with self.subTest(value=value):
                result = clean(
                    f'<img width="{value}" '
                    f'height="{value}">'
                )

                self.assertNotIn("width=", result)
                self.assertNotIn("height=", result)

    def test_dimension_boundaries(self):
        html = '<img width="1" height="4096">'
        self.assertEqual(clean(html), html)

    def test_invalid_loading_removed(self):
        self.assertNotIn(
            "loading=",
            clean('<img loading="invalid">'),
        )

    def test_arbitrary_class_removed(self):
        self.assertEqual(
            clean('<figure class="custom"></figure>'),
            "<figure></figure>",
        )

    def test_caption_events_removed(self):
        self.assertEqual(
            clean(
                '<figcaption onclick="alert(1)">'
                'Caption</figcaption>'
            ),
            "<figcaption>Caption</figcaption>",
        )

    def test_long_alt_removed(self):
        html = '<img alt="' + "a" * 1001 + '">'
        self.assertNotIn("alt=", clean(html))

    def test_escaped_alt(self):
        text = 'Image "example" <test>'
        html = (
            '<img alt="'
            + escape(text, quote=True)
            + '">'
        )

        result = clean(html)

        self.assertNotIn("<test>", result)
        self.assertIn("&lt;test&gt;", result)

    def test_idempotence(self):
        html = (
            '<figure class="pdf-image">'
            f'<img src="{URL}" onerror="alert(1)">'
            '<figcaption>Figure 1</figcaption>'
            '</figure>'
        )

        result = clean(html)

        self.assertEqual(clean(result), result)


if __name__ == "__main__":
    unittest.main()
