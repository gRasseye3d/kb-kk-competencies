"""Regression tests for the PDF conversion pipeline."""

import tempfile
import unittest

from pathlib import Path
from collections import Counter
from html.parser import HTMLParser

from pypdf import PdfWriter
from pypdf.generic import (
    NameObject,
    DictionaryObject,
    DecodedStreamObject,
)

from app.pdf_converter import (
    extract_document,
    PDFValidationError,
)

from app.pdf_converter.models import (
    BoundingBox,
    TextSpan,
    TextLine,
    StructuredLine,
    ContentBlock,
    ListItem,
    ListBlock,
)

from app.pdf_converter.layout import (
    reconstruct_document_lines,
)

from app.pdf_converter.structure import (
    classify_lines,
)

from app.pdf_converter.paragraphs import (
    reconstruct_blocks,
)

from app.pdf_converter.lists import (
    reconstruct_lists,
)

from app.pdf_converter.headers_footers import (
    filter_repeated_headers_footers,
)

from app.pdf_converter.reading_order import (
    restore_page_order,
)

from app.pdf_converter.html_builder import (
    render_line,
    render_content_block,
    render_list,
    render_preview,
)

from app.pdf_converter.service import convert_pdf


def make_line(
    text,
    x0=40,
    x1=260,
    top=100,
    size=10,
    page=1,
    level=0,
):
    return StructuredLine(
        line=TextLine(
            page_number=page,
            text=text,
            bbox=BoundingBox(
                x0, top, x1, top + size
            ),
            font_size=size,
        ),
        kind="heading" if level else "paragraph",
        heading_level=level,
    )


def make_pdf(path):

    writer = PdfWriter()

    page = writer.add_blank_page(
        width=595,
        height=842,
    )

    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })

    font_ref = writer._add_object(font)

    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): font_ref,
        }),
    })

    stream = DecodedStreamObject()

    stream.set_data(
        b"BT /F1 20 Tf 40 790 Td "
        b"(Test document) Tj ET\n"
        b"BT /F1 10 Tf 40 740 Td "
        b"(First paragraph of the article.) Tj ET\n"
        b"BT /F1 10 Tf 40 710 Td "
        b"(Second paragraph of the article.) Tj ET\n"
    )

    page[NameObject("/Contents")] = (
        writer._add_object(stream)
    )

    writer.add_metadata({
        "/Title": "Test document",
    })

    with path.open("wb") as output:
        writer.write(output)


class TagCollector(HTMLParser):

    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)


class PDFConverterTests(unittest.TestCase):

    def test_invalid_pdf(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "invalid.pdf"
            path.write_bytes(b"Not a PDF")

            with self.assertRaises(PDFValidationError):
                extract_document(path)

    def test_empty_pdf(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "empty.pdf"
            path.touch()

            with self.assertRaises(PDFValidationError):
                extract_document(path)

    def test_extraction_and_metadata(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "test.pdf"
            make_pdf(path)

            document = extract_document(path)

            self.assertEqual(document.page_count, 1)
            self.assertEqual(document.title, "Test document")

            self.assertIn(
                "First paragraph",
                document.pages[0].text,
            )

            self.assertFalse(
                document.pages[0].requires_ocr
            )

    def test_line_reconstruction(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "test.pdf"
            make_pdf(path)

            document = extract_document(path)

            lines = reconstruct_document_lines(document)

            self.assertEqual(len(lines), 3)

            self.assertEqual(
                lines[0].text,
                "Test document",
            )

            self.assertEqual(
                sum(len(line.spans) for line in lines),
                sum(
                    len(page.spans)
                    for page in document.pages
                ),
            )

    def test_heading_detection(self):

        source = [
            make_line("Document title", top=20, size=20),
            make_line(
                "First ordinary paragraph of the document.",
                top=80,
            ),
            make_line(
                "Second ordinary paragraph of the document.",
                top=110,
            ),
        ]

        result = classify_lines([
            item.line for item in source
        ])

        self.assertEqual(result[0].kind, "heading")
        self.assertEqual(result[0].heading_level, 1)
        self.assertEqual(result[1].kind, "paragraph")
        self.assertEqual(result[2].kind, "paragraph")

    def test_paragraph_reconstruction(self):

        source = [
            make_line("First line", top=100),
            make_line("second line.", top=112),
            make_line("Another paragraph.", top=160),
        ]

        blocks = reconstruct_blocks(source)

        self.assertEqual(len(blocks), 2)

        self.assertEqual(
            blocks[0].text,
            "First line second line.",
        )

        self.assertEqual(
            sum(len(block.lines) for block in blocks),
            len(source),
        )

    def test_list_reconstruction(self):

        source = [
            make_line("1. First item", top=100),
            make_line("2. Second item", top=114),
            make_line("3. Third item", top=128),
        ]

        blocks = reconstruct_blocks(source)
        result = reconstruct_lists(blocks)

        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], ListBlock)
        self.assertEqual(len(result[0].items), 3)
        self.assertEqual(result[0].start, 1)

    def test_header_footer_filter(self):

        source = []

        for page in range(1, 5):

            source.extend([
                make_line(
                    "Repeated header",
                    top=15,
                    page=page,
                ),
                make_line(
                    "Repeated body",
                    top=200,
                    page=page,
                ),
                make_line(
                    "Repeated footer",
                    top=790,
                    page=page,
                ),
                make_line(
                    str(page),
                    x0=280,
                    x1=290,
                    top=820,
                    page=page,
                ),
            ])

        result = filter_repeated_headers_footers(
            source,
            {
                page: (595, 842)
                for page in range(1, 5)
            },
        )

        self.assertEqual(len(result.lines), 4)
        self.assertEqual(len(result.excluded), 12)

        self.assertEqual(
            Counter(map(id, source)),
            Counter(
                map(
                    id,
                    result.lines + [
                        item.source
                        for item in result.excluded
                    ],
                )
            ),
        )

    def test_two_column_order(self):

        left = [
            make_line(
                f"Left column {i}",
                top=70 + i * 20,
            )
            for i in range(6)
        ]

        right = [
            make_line(
                f"Right column {i}",
                x0=330,
                x1=550,
                top=78 + i * 20,
            )
            for i in range(6)
        ]

        source = [
            item
            for pair in zip(left, right)
            for item in pair
        ]

        result = restore_page_order(
            1, source, 595
        )

        self.assertEqual(result.mode, "two_columns")
        self.assertEqual(result.lines, left + right)

    def test_table_like_order_protection(self):

        left = [
            make_line(
                f"Left cell {i}",
                top=70 + i * 20,
            )
            for i in range(6)
        ]

        right = [
            make_line(
                f"Right cell {i}",
                x0=330,
                x1=550,
                top=70 + i * 20,
            )
            for i in range(6)
        ]

        result = restore_page_order(
            1, left + right, 595
        )

        self.assertEqual(result.mode, "visual")

    def test_html_escaping(self):

        block = ContentBlock(
            page_number=1,
            kind="paragraph",
            text="<script>alert(1)</script>",
            bbox=BoundingBox(10, 10, 100, 20),
        )

        html = render_content_block(block)

        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_inline_formatting(self):

        box = BoundingBox(10, 10, 100, 20)

        span = TextSpan(
            text="Formatted text",
            bbox=box,
            font_name="Arial-BoldItalic",
            font_size=10,
            bold=True,
            italic=True,
        )

        line = TextLine(
            page_number=1,
            text=span.text,
            bbox=box,
            spans=[span],
            font_size=10,
        )

        self.assertEqual(
            render_line(line),
            "<em><strong>Formatted text</strong></em>",
        )

    def test_ordered_list_html(self):

        block = ContentBlock(
            page_number=1,
            kind="paragraph",
            text="2. Item",
            bbox=BoundingBox(10, 10, 100, 20),
        )

        result = render_list(
            ListBlock(
                page_number=1,
                list_type="ordered",
                start=2,
                marker_style=".",
                items=[
                    ListItem(
                        marker="2.",
                        text="Item",
                        source=block,
                        ordinal=2,
                    ),
                ],
            )
        )

        self.assertIn('<ol start="2">', result)
        self.assertIn("<li>Item</li>", result)

    def test_complete_conversion(self):

        with tempfile.TemporaryDirectory() as directory:

            path = Path(directory) / "test.pdf"
            make_pdf(path)

            result = convert_pdf(path)

            self.assertEqual(result.page_count, 1)

            self.assertEqual(
                result.title,
                "Test document",
            )

            self.assertIn(
                "<h1>Test document</h1>",
                result.html,
            )

            self.assertIn(
                "First paragraph of the article.",
                result.html,
            )

            self.assertIn(
                "Second paragraph of the article.",
                result.html,
            )

            parser = TagCollector()
            parser.feed(result.html)
            parser.close()

            for forbidden in (
                "script", "iframe", "object", "embed"
            ):
                self.assertNotIn(
                    forbidden,
                    parser.tags,
                )

            preview = render_preview(
                result.title,
                result.filename,
                result.html,
                result.warnings,
            )

            self.assertTrue(
                preview.startswith("<!DOCTYPE html>")
            )

            self.assertIn(
                'charset="utf-8"',
                preview,
            )

            self.assertIn(
                "Content-Security-Policy",
                preview,
            )


if __name__ == "__main__":
    unittest.main()
