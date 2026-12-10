"""Tests for safe PDF hyperlink extraction."""

import unittest

from app.pdf_converter.models import (
    BoundingBox,
    TextSpan,
)

from app.pdf_converter.hyperlinks import (
    HyperlinkRegion,
    validate_href,
    valid_bbox,
    span_coverage,
    assign_span_hyperlinks,
)


class HyperlinkTests(unittest.TestCase):

    def make_span(self):

        return TextSpan(
            text="Documentation",
            bbox=BoundingBox(10, 10, 100, 20),
            font_name="Helvetica",
            font_size=10,
            bold=True,
        )

    def test_safe_uris(self):

        for uri in (
            "https://example.com",
            "http://example.com/docs",
            "https://example.com:8443/a",
            "https://example.com/a?x=1&y=2",
            "https://example.com/a%20b",
            "https://example.com/#section",
            "https://[::1]/docs",
            "mailto:user@example.com",
            "mailto:user@example.com?subject=Help",
        ):

            with self.subTest(uri=uri):
                self.assertEqual(validate_href(uri), uri)

    def test_unsafe_uris(self):

        for uri in (
            None,
            123,
            "",
            "javascript:alert(1)",
            "JaVaScRiPt:alert(1)",
            "data:text/html,test",
            "file:///etc/passwd",
            "ftp://example.com",
            "//example.com",
            "/relative/path",
            "#section",
            "https://",
            "https:///example.com",
            "https://example.com:99999",
            "https://example.com:abc",
            "https://user:password@example.com",
            "https://example.com\\test",
            " https://example.com",
            "https://example.com\n",
            "https://example.com/a b",
            "https://example.com/%0A",
            "https://example.com/%00",
            "https://example.com/%zz",
            "mailto:",
            "mailto:invalid",
            "mailto:@example.com",
            "mailto:user@",
            "mailto:user@example.com?subject=x%0D%0A",
            "https://example.com/" + "a" * 4096,
        ):

            with self.subTest(uri=uri):
                self.assertIsNone(validate_href(uri))

    def test_full_coverage(self):

        box = BoundingBox(10, 10, 100, 20)

        self.assertEqual(span_coverage(box, box), 1.0)

    def test_no_coverage(self):

        self.assertEqual(
            span_coverage(
                BoundingBox(10, 10, 100, 20),
                BoundingBox(110, 10, 200, 20),
            ),
            0.0,
        )

    def test_invalid_geometry(self):

        for box in (
            BoundingBox(10, 10, 10, 20),
            BoundingBox(10, 20, 100, 10),
            BoundingBox(float("nan"), 10, 100, 20),
            BoundingBox(10, 10, float("inf"), 20),
        ):

            self.assertFalse(valid_bbox(box))

    def test_assign_link(self):

        span = self.make_span()

        count = assign_span_hyperlinks(
            [span],
            [
                HyperlinkRegion(
                    "https://example.com",
                    span.bbox,
                )
            ],
        )

        self.assertEqual(count, 1)
        self.assertEqual(span.href, "https://example.com")
        self.assertTrue(span.bold)
        self.assertEqual(span.text, "Documentation")

    def test_partial_coverage_fallback(self):

        span = self.make_span()

        count = assign_span_hyperlinks(
            [span],
            [
                HyperlinkRegion(
                    "https://example.com",
                    BoundingBox(10, 10, 50, 20),
                )
            ],
        )

        self.assertEqual(count, 0)
        self.assertIsNone(span.href)

    def test_conflicting_links(self):

        span = self.make_span()

        count = assign_span_hyperlinks(
            [span],
            [
                HyperlinkRegion(
                    "https://example.com",
                    span.bbox,
                ),
                HyperlinkRegion(
                    "https://example.org",
                    span.bbox,
                ),
            ],
        )

        self.assertEqual(count, 0)
        self.assertIsNone(span.href)

    def test_duplicate_same_link(self):

        span = self.make_span()

        region = HyperlinkRegion(
            "https://example.com",
            span.bbox,
        )

        count = assign_span_hyperlinks(
            [span],
            [region, region],
        )

        self.assertEqual(count, 1)

    def test_unsafe_region(self):

        span = self.make_span()

        count = assign_span_hyperlinks(
            [span],
            [
                HyperlinkRegion(
                    "javascript:alert(1)",
                    span.bbox,
                )
            ],
        )

        self.assertEqual(count, 0)
        self.assertIsNone(span.href)

    def test_multiple_spans(self):

        first = self.make_span()

        second = TextSpan(
            text="Settings",
            bbox=BoundingBox(110, 10, 160, 20),
            font_name="Helvetica",
            font_size=10,
        )

        count = assign_span_hyperlinks(
            [first, second],
            [
                HyperlinkRegion(
                    "https://example.com",
                    BoundingBox(5, 5, 165, 25),
                )
            ],
        )

        self.assertEqual(count, 2)
        self.assertEqual(first.href, second.href)


if __name__ == "__main__":
    unittest.main()
