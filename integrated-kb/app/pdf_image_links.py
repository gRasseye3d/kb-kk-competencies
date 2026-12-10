"""Map converted image references to protected API URLs."""

import re

from html.parser import HTMLParser
from uuid import UUID

from .pdf_image_storage import ASSET_NAME


SOURCE_URL = re.compile(
    r"images/([0-9a-f]{64}\.png)"
)

SRC_ATTRIBUTE = re.compile(
    r'(\s+src=")(images/[0-9a-f]{64}\.png)(")',
    re.IGNORECASE,
)


class ImageLinkMapper(HTMLParser):

    def __init__(self, html, mapping):
        super().__init__(convert_charrefs=False)

        self.html = html
        self.mapping = mapping
        self.replacements = []
        self.line_offsets = [0]

        for match in re.finditer("\n", html):
            self.line_offsets.append(match.end())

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

        match = SOURCE_URL.fullmatch(source or "")

        if not match:
            raise ValueError(
                "Invalid converted image source"
            )

        filename = match.group(1)

        if filename not in self.mapping:
            raise ValueError(
                "Image asset is not registered"
            )

        raw = self.get_starttag_text()

        matches = list(
            SRC_ATTRIBUTE.finditer(raw)
        )

        if (
            len(matches) != 1
            or matches[0].group(2) != source
        ):
            raise ValueError(
                "Unexpected image attribute format"
            )

        line, column = self.getpos()

        offset = (
            self.line_offsets[line - 1]
            + column
        )

        start, end = matches[0].span(2)

        self.replacements.append((
            offset + start,
            offset + end,
            self.mapping[filename],
        ))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def render(self):

        self.feed(self.html)
        self.close()

        result = self.html

        for start, end, value in reversed(
            self.replacements
        ):
            result = (
                result[:start]
                + value
                + result[end:]
            )

        return result


def map_image_urls(html, stored_images):

    if not isinstance(html, str):
        raise ValueError("Invalid article HTML")

    mapping = {}
    used_ids = set()

    for image in stored_images:

        filename = image.source_filename

        if not ASSET_NAME.fullmatch(filename):
            raise ValueError(
                "Invalid image asset filename"
            )

        try:
            image_id = str(UUID(image.id))
        except (ValueError, TypeError, AttributeError):
            raise ValueError(
                "Invalid image identifier"
            ) from None

        if image.id != image_id:
            raise ValueError(
                "Invalid image identifier format"
            )

        if filename in mapping:
            raise ValueError(
                "Duplicate image asset"
            )

        if image_id in used_ids:
            raise ValueError(
                "Duplicate image identifier"
            )

        used_ids.add(image_id)

        mapping[filename] = (
            "/api/pdf-images/" + image_id
        )

    return ImageLinkMapper(
        html, mapping
    ).render()
