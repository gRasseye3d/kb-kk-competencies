"""Safely identify and exclude confirmed scan images."""

import re

from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser


IMAGE_DESCRIPTION = re.compile(
    r"Изображение ([1-9][0-9]*) "
    r"из исходного PDF, "
    r"страница ([1-9][0-9]*)"
)

PROTECTED_IMAGE_URL = re.compile(
    r"/api/pdf-images/"
    r"[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12}"
)


class ScanReviewError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ScanImage:

    page_number: int
    image_number: int
    source: str
    start: int
    end: int


class ScanImageParser(HTMLParser):

    def __init__(self, html):

        super().__init__(convert_charrefs=True)

        self.html = html
        self.images = []
        self.line_offsets = [0]

        for match in re.finditer("\n", html):
            self.line_offsets.append(match.end())

    def handle_starttag(self, tag, attrs):

        if tag != "img":
            return

        values = dict(attrs)

        if len(values) != len(attrs):
            raise ScanReviewError(
                "Duplicate image attributes"
            )

        description = values.get("alt") or ""
        source = values.get("src") or ""

        match = IMAGE_DESCRIPTION.fullmatch(
            description
        )

        if match is None:
            return

        if not PROTECTED_IMAGE_URL.fullmatch(source):
            raise ScanReviewError(
                "Invalid protected image URL"
            )

        image_number = int(match.group(1))
        page_number = int(match.group(2))

        line, column = self.getpos()

        start = (
            self.line_offsets[line - 1] + column
        )

        raw = self.get_starttag_text()
        end = start + len(raw)

        if self.html[start:end] != raw:
            raise ScanReviewError(
                "Image position mismatch"
            )

        self.images.append(
            ScanImage(
                page_number=page_number,
                image_number=image_number,
                source=source,
                start=start,
                end=end,
            )
        )


def identify_scan_images(html):

    parser = ScanImageParser(html)

    parser.feed(html)
    parser.close()

    identities = Counter(
        (image.page_number, image.image_number)
        for image in parser.images
    )

    if any(count != 1 for count in identities.values()):
        raise ScanReviewError(
            "Duplicate image placement"
        )

    return tuple(parser.images)


def exclude_scan_images(
    html,
    candidates,
    confirmed_pages,
    page_count,
):

    if type(page_count) is not int or not 1 <= page_count <= 300:
        raise ScanReviewError("Invalid page count")

    requested = list(confirmed_pages)

    if any(
        type(number) is not int
        or not 1 <= number <= page_count
        for number in requested
    ):
        raise ScanReviewError(
            "Invalid confirmed page"
        )

    if len(set(requested)) != len(requested):
        raise ScanReviewError(
            "Duplicate confirmed page"
        )

    eligible = {
        candidate["page_number"]
        for candidate in candidates
        if candidate["eligible"] is True
    }

    if not set(requested) <= eligible:
        raise ScanReviewError(
            "Page is not eligible for exclusion"
        )

    images = identify_scan_images(html)
    selected = []

    for number in requested:

        matches = [
            image
            for image in images
            if image.page_number == number
        ]

        if len(matches) != 1:
            raise ScanReviewError(
                "Expected exactly one scan image"
            )

        selected.append(matches[0])

    updated = html

    for image in sorted(
        selected,
        key=lambda item: item.start,
        reverse=True,
    ):

        updated = (
            updated[:image.start]
            + updated[image.end:]
        )

    return updated
