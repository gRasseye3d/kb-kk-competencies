"""Extract protected PDF image references from article HTML."""

import re

from html.parser import HTMLParser
from uuid import UUID


IMAGE_PREFIX = "/api/pdf-images/"

IMAGE_REFERENCE = re.compile(
    r"/api/pdf-images/"
    r"([0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12})",
    re.IGNORECASE,
)


class PDFImageReferenceParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.image_ids = set()

    def handle_starttag(self, tag, attrs):

        if tag != "img":
            return

        sources = [
            value for name, value in attrs
            if name == "src"
        ]

        if len(sources) != 1:
            raise ValueError(
                "Image must have exactly one source"
            )

        source = sources[0]

        if not isinstance(source, str):
            raise ValueError(
                "Invalid image source"
            )

        match = IMAGE_REFERENCE.fullmatch(source)

        if match is None:
            raise ValueError(
                "Invalid PDF image reference"
            )

        image_id = str(UUID(match.group(1)))

        if source != IMAGE_PREFIX + image_id:
            raise ValueError(
                "Invalid PDF image reference format"
            )

        self.image_ids.add(image_id)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def extract_pdf_image_ids(html):
    """Return unique protected image identifiers."""

    if not isinstance(html, str):
        raise ValueError("Invalid article HTML")

    parser = PDFImageReferenceParser()

    parser.feed(html)
    parser.close()

    return parser.image_ids
