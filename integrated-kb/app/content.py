"""HTML is untrusted, including revisions created before this release."""
import re

import bleach

VIDEO_URL = re.compile(
    r"^/api/videos/[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12}$",
    re.IGNORECASE,
)


PDF_ID = re.compile(
    r"^[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12}$",
    re.IGNORECASE,
)


TAGS = [
    'p', 'br', 'b', 'strong', 'i', 'em', 'u',
    'h1', 'h2', 'h3', 'h4', 'ul', 'ol', 'li',
    'blockquote', 'pre', 'code', 'table',
    'thead', 'tbody', 'tr', 'th', 'td',
    'a', 'div', 'span', 'video',
    'figure', 'figcaption', 'img',
]


LIST_ORDINAL = re.compile(r"^[1-9][0-9]{0,5}$")

ORDERED_LIST_TYPES = frozenset(
    ("1", "a", "A", "i", "I")
)


TABLE_SPAN = re.compile(r"^[1-9][0-9]{0,2}$")

TABLE_SCOPES = frozenset(
    ("row", "col", "rowgroup", "colgroup")
)

MAX_TABLE_SPAN = 100


PDF_IMAGE_URL = re.compile(
    r"^/api/pdf-images/[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12}$",
    re.IGNORECASE,
)

IMAGE_DIMENSION = re.compile(r"^[1-9][0-9]{0,3}$")

MAX_IMAGE_DIMENSION = 4096
MAX_IMAGE_ALT_LENGTH = 1000


def allowed_attribute(tag, name, value):

    if tag == 'figure' and name == 'class':
        return value == 'pdf-image'

    if tag == 'img':

        if name == 'src':
            return bool(PDF_IMAGE_URL.fullmatch(value))

        if name == 'alt':
            return len(value) <= MAX_IMAGE_ALT_LENGTH

        if name in ('width', 'height'):
            return (
                bool(IMAGE_DIMENSION.fullmatch(value))
                and 1 <= int(value) <= MAX_IMAGE_DIMENSION
            )

        if name == 'loading':
            return value == 'lazy'

        return False


    # Preserve only explicitly supported table attributes.

    if tag == 'th' and name == 'scope':
        return value in TABLE_SCOPES

    if tag in ('td', 'th') and name in ('rowspan', 'colspan'):
        return (
            bool(TABLE_SPAN.fullmatch(value))
            and 1 <= int(value) <= MAX_TABLE_SPAN
        )

    # Preserve only explicitly supported list attributes.

    if tag == 'ul' and name == 'class':
        return value == 'original-markers'

    if tag == 'span' and name == 'class':
        return value == 'list-marker'

    if tag == 'ol':
        if name == 'type':
            return value in ORDERED_LIST_TYPES

        if name == 'start':
            return bool(LIST_ORDINAL.fullmatch(value))

    if tag == 'li' and name == 'value':
        return bool(LIST_ORDINAL.fullmatch(value))

    if tag == 'a':
        return name in ('href', 'title')

    if tag in ('pre', 'code'):
        return name == 'data-lang'

    if tag == 'video':
        if name == 'src':
            return bool(VIDEO_URL.fullmatch(value))

        if name == 'controls':
            return True

        if name == 'preload':
            return value in ('none', 'metadata')

    if tag == 'div' and name == 'data-pdf-id':
        return bool(PDF_ID.fullmatch(value))

    return False


def clean(html):
    return bleach.clean(
        html or '',
        tags=TAGS,
        attributes=allowed_attribute,
        protocols=['http', 'https', 'mailto'],
        strip=True,
    )
