"""Regression tests for the complete PDF conversion pipeline."""

import hashlib
import re
import shutil
import tempfile
import unittest

from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)

from app.pdf_converter.exceptions import (
    PDFValidationError,
)

from app.pdf_converter.full_service import (
    convert_full_article,
)

from app.pdf_converter.article_preview import (
    render_full_preview,
)

from app.pdf_converter.article_html import (
    render_image,
)

from app.pdf_converter.image_optimizer import (
    ImagePlacement,
)

from app.pdf_converter.models import (
    BoundingBox,
)


class HTMLInspector(HTMLParser):

    def __init__(self):

        super().__init__(
            convert_charrefs=True
        )

        self.tags = []
        self.images = []
        self.links = []
        self.csp = ""

    def handle_starttag(self, tag, attrs):

        self.tags.append(tag)

        attributes = dict(attrs)

        if tag == "img":

            self.images.append(attributes)

        if tag == "a":

            self.links.append(
                attributes.get("href")
            )

        if (
            tag == "meta"
            and attributes.get(
                "http-equiv", ""
            ).lower()
            == "content-security-policy"
        ):

            self.csp = attributes.get(
                "content", ""
            )


def inspect_html(html):

    inspector = HTMLInspector()
    inspector.feed(html)
    inspector.close()

    return inspector


def make_text_pdf(path):

    writer = PdfWriter()

    page = writer.add_blank_page(
        width=612,
        height=792,
    )

    font = DictionaryObject({
        NameObject("/Type"):
            NameObject("/Font"),

        NameObject("/Subtype"):
            NameObject("/Type1"),

        NameObject("/BaseFont"):
            NameObject("/Helvetica"),
    })

    font_reference = writer._add_object(
        font
    )

    page[NameObject("/Resources")] = (
        DictionaryObject({
            NameObject("/Font"):
                DictionaryObject({
                    NameObject("/F1"):
                        font_reference,
                }),
        })
    )

    stream = DecodedStreamObject()

    stream.set_data(
        b"BT /F1 20 Tf 50 740 Td "
        b"(Test document) Tj ET\n"
        b"BT /F1 10 Tf 50 690 Td "
        b"(First paragraph of the document.) "
        b"Tj ET\n"
        b"BT /F1 10 Tf 50 650 Td "
        b"(Second paragraph of the document.) "
        b"Tj ET\n"
    )

    page[NameObject("/Contents")] = (
        writer._add_object(stream)
    )

    writer.add_metadata({
        "/Title": "Regression test",
    })

    with path.open("wb") as output:

        writer.write(output)


def checksum(path):

    with path.open("rb") as stream:

        return hashlib.file_digest(
            stream, "sha256"
        ).hexdigest()


class FullConversionTests(unittest.TestCase):

    def setUp(self):

        self.temporary = (
            tempfile.TemporaryDirectory()
        )

        self.addCleanup(
            self.temporary.cleanup
        )

        self.root = Path(
            self.temporary.name
        )

        self.source = (
            self.root / "document.pdf"
        )

        make_text_pdf(self.source)

    def convert(self):

        return convert_full_article(
            self.source,
            self.root / "output",
        )

    def make_placement(self):

        return ImagePlacement(
            page_number=1,
            image_number=1,
            bbox=BoundingBox(
                10, 20, 110, 120
            ),
            asset_filename=(
                "a" * 64 + ".png"
            ),
            width=200,
            height=200,
        )

    def test_complete_text_conversion(self):

        result = self.convert()

        self.assertEqual(
            result.page_count, 1
        )

        self.assertEqual(
            result.title,
            "Test document",
        )

        self.assertIn(
            "First paragraph",
            result.html,
        )

        self.assertIn(
            "Second paragraph",
            result.html,
        )

        self.assertEqual(
            result.article.table_count, 0
        )

        self.assertEqual(
            result.article.image_count, 0
        )

    def test_source_line_accounting(self):

        result = self.convert()

        article = result.article

        self.assertGreater(
            article.source_line_count, 0
        )

        self.assertEqual(
            article.source_line_count,
            article.preserved_line_count
            + article.replaced_table_line_count,
        )

    def test_original_pdf_unchanged(self):

        before = checksum(self.source)

        self.convert()

        self.assertEqual(
            before,
            checksum(self.source),
        )

    def test_invalid_pdf_rejected(self):

        invalid = (
            self.root / "invalid.pdf"
        )

        invalid.write_bytes(
            b"This is not a PDF"
        )

        with self.assertRaises(
            PDFValidationError
        ):

            convert_full_article(
                invalid,
                self.root / "invalid-output",
            )

    def test_existing_destination_rejected(self):

        destination = (
            self.root / "existing"
        )

        destination.mkdir()

        marker = destination / "keep.txt"

        marker.write_text(
            "preserve me",
            encoding="utf-8",
        )

        with self.assertRaises(
            FileExistsError
        ):

            convert_full_article(
                self.source,
                destination,
            )

        self.assertEqual(
            marker.read_text(
                encoding="utf-8"
            ),
            "preserve me",
        )

    def test_temporary_images_cleaned(self):

        self.convert()

        destination = (
            self.root / "output"
        )

        self.assertTrue(
            (destination / "images").is_dir()
        )

        self.assertEqual(
            list(destination.glob(
                "pdf-conversion-*"
            )),
            [],
        )

    def test_image_document_conversion(self):

        image_pdf = (
            self.root / "image.pdf"
        )

        with Image.new(
            "RGB",
            (160, 120),
            (20, 100, 180),
        ) as image:

            image.save(
                image_pdf,
                format="PDF",
                resolution=72,
            )

        destination = (
            self.root / "image-output"
        )

        result = convert_full_article(
            image_pdf,
            destination,
        )

        inspector = inspect_html(
            result.html
        )

        self.assertEqual(
            result.article.image_count, 1
        )

        self.assertEqual(
            len(inspector.images), 1
        )

        attributes = inspector.images[0]

        self.assertRegex(
            attributes["src"],
            r"^images/[0-9a-f]{64}\.png$",
        )

        image_path = (
            destination
            / attributes["src"]
        )

        self.assertTrue(
            image_path.is_file()
        )

        with Image.open(
            image_path
        ) as image:

            self.assertEqual(
                image.format, "PNG"
            )

            self.assertEqual(
                image.size,
                (
                    int(attributes["width"]),
                    int(attributes["height"]),
                ),
            )

            image.verify()

    def test_image_html(self):

        html = render_image(
            self.make_placement()
        )

        inspector = inspect_html(html)

        self.assertEqual(
            len(inspector.images), 1
        )

        attributes = inspector.images[0]

        self.assertEqual(
            attributes["src"],
            "images/" + "a" * 64 + ".png",
        )

        self.assertEqual(
            attributes["width"], "200"
        )

        self.assertEqual(
            attributes["height"], "200"
        )

    def test_invalid_image_filenames(self):

        placement = self.make_placement()

        for filename in (
            "../outside.png",
            "/etc/passwd",
            "https://example.com/image.png",
            'image" onerror="alert(1).png',
            "image.jpg",
        ):

            with self.subTest(
                filename=filename
            ):

                with self.assertRaises(
                    ValueError
                ):

                    render_image(
                        replace(
                            placement,
                            asset_filename=filename,
                        )
                    )

    def test_invalid_image_dimensions(self):

        placement = self.make_placement()

        for width in (0, -1):

            with self.subTest(width=width):

                with self.assertRaises(
                    ValueError
                ):

                    render_image(
                        replace(
                            placement,
                            width=width,
                        )
                    )

    def test_preview_structure(self):

        result = self.convert()

        html = render_full_preview(
            result
        )

        inspector = inspect_html(html)

        self.assertTrue(
            html.startswith("<!DOCTYPE html>")
        )

        self.assertEqual(
            inspector.tags.count("article"),
            1,
        )

        self.assertIn(
            "First paragraph",
            html,
        )

        self.assertIn(
            "charset=\"utf-8\"",
            html,
        )

    def test_preview_original_pdf_link(self):

        result = self.convert()

        destination = (
            self.root / "output"
        )

        original = (
            destination / "original.pdf"
        )

        shutil.copyfile(
            self.source,
            original,
        )

        inspector = inspect_html(
            render_full_preview(result)
        )

        self.assertEqual(
            inspector.links,
            ["original.pdf"],
        )

        self.assertEqual(
            checksum(original),
            checksum(self.source),
        )

    def test_preview_security_policy(self):

        result = self.convert()

        inspector = inspect_html(
            render_full_preview(result)
        )

        for directive in (
            "default-src 'none'",
            "script-src 'none'",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
            "img-src 'self'",
        ):

            self.assertIn(
                directive,
                inspector.csp,
            )

        for forbidden in (
            "script",
            "iframe",
            "object",
            "embed",
            "form",
        ):

            self.assertNotIn(
                forbidden,
                inspector.tags,
            )

    def test_preview_metadata_escaping(self):

        result = self.convert()

        modified = replace(
            result,
            title="<script>alert(1)</script>",
            filename="<b>document.pdf</b>",
            warnings=[
                "<img src=x onerror=alert(1)>"
            ],
        )

        html = render_full_preview(
            modified
        )

        inspector = inspect_html(html)

        self.assertNotIn(
            "script",
            inspector.tags,
        )

        self.assertNotIn(
            "img",
            inspector.tags,
        )

        self.assertIn(
            "&lt;script&gt;",
            html,
        )

        self.assertIn(
            "&lt;b&gt;document.pdf&lt;/b&gt;",
            html,
        )

    def test_preview_without_warnings(self):

        result = replace(
            self.convert(),
            warnings=[],
        )

        html = render_full_preview(
            result
        )

        self.assertNotIn(
            '<aside class="warnings">',
            html,
        )


if __name__ == "__main__":

    unittest.main()
