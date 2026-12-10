"""Reconstruct semantic text blocks from classified lines."""

import re

from .models import (
    BoundingBox,
    ContentBlock,
    PDFDocument,
    StructuredLine,
    ImageRegion,
)

from .structure import detect_document_structure


UNICODE_NUMBER_GROUPS = (
    ("unicode-circled", "⓪①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳", 0),
    ("unicode-negative-circled", "❶❷❸❹❺❻❼❽❾❿", 1),
    ("unicode-parenthesized", "⑴⑵⑶⑷⑸⑹⑺⑻⑼⑽⑾⑿⒀⒁⒂⒃⒄⒅⒆⒇", 1),
    ("unicode-full-stop", "⒈⒉⒊⒋⒌⒍⒎⒏⒐⒑⒒⒓⒔⒕⒖⒗⒘⒙⒚⒛", 1),
    ("unicode-double-circled", "⓵⓶⓷⓸⓹⓺⓻⓼⓽⓾", 1),
)

UNICODE_NUMBER_MARKERS = {
    marker: (style, ordinal)
    for style, markers, start in UNICODE_NUMBER_GROUPS
    for ordinal, marker in enumerate(markers, start=start)
}

UNICODE_NUMBER_PATTERN = re.compile(
    r"^\s*(["
    + re.escape("".join(UNICODE_NUMBER_MARKERS))
    + r"])\s+(\S.*)$"
)


BRACKETED_NUMBER_PATTERN = re.compile(
    r"^\s*(\([0-9]{1,6}\)|\[[0-9]{1,6}\])"
    r"\s+(\S.*)$"
)


from .bullet_markers import BULLET_PATTERN
from .bullet_markers import match_bullet


LIST_PATTERN = re.compile(
    r"^\s*(?:"
    r"\d+(?:\.\d+)*[.)]\s+|"
    r"[A-Za-zА-Яа-яЁё][.)]\s+)"
)



CONTEXTUAL_MARKER_PATTERN = re.compile(
    r"^\s*([A-Z]{1,15}|[a-z]{1,15})([.)])\s+(.+)$"
)

ROMAN_PATTERN = re.compile(
    r"M{0,3}"
    r"(?:CM|CD|D?C{0,3})"
    r"(?:XC|XL|L?X{0,3})"
    r"(?:IX|IV|V?I{0,3})"
)

ROMAN_VALUES = {
    "I": 1,
    "V": 5,
    "X": 10,
    "L": 50,
    "C": 100,
    "D": 500,
    "M": 1000,
}


def roman_ordinal(marker: str) -> int | None:
    """Return the value of a canonical Roman numeral."""

    if not marker:
        return None

    if not (
        marker.isupper() or marker.islower()
    ):
        return None

    value = marker.upper()

    if ROMAN_PATTERN.fullmatch(value) is None:
        return None

    total = 0
    previous = 0

    for char in reversed(value):

        current = ROMAN_VALUES[char]

        if current < previous:
            total -= current
        else:
            total += current

        previous = current

    return total if 1 <= total <= 3999 else None


def latin_boundary_ordinal(
    marker: str,
) -> int | None:
    """Return an ordinal for a short Latin marker."""

    if not 1 <= len(marker) <= 2:
        return None

    if not (
        marker.isupper() or marker.islower()
    ):
        return None

    if not marker.isascii() or not marker.isalpha():
        return None

    result = 0

    for char in marker.lower():

        result = (
            result * 26
            + ord(char)
            - ord("a")
            + 1
        )

    return result


def detect_contextual_list_boundaries(
    lines: list[StructuredLine],
) -> set[int]:
    """Detect extended markers using neighboring lines."""

    boundaries: set[int] = set()

    for previous, current in zip(
        lines,
        lines[1:],
    ):

        if (
            previous.kind != "paragraph"
            or current.kind != "paragraph"
        ):
            continue

        a = previous.line
        b = current.line

        if a.page_number != b.page_number:
            continue

        first = CONTEXTUAL_MARKER_PATTERN.match(
            a.text
        )

        second = CONTEXTUAL_MARKER_PATTERN.match(
            b.text
        )

        if first is None or second is None:
            continue

        first_marker, first_punctuation, _ = (
            first.groups()
        )

        second_marker, second_punctuation, _ = (
            second.groups()
        )

        if first_punctuation != second_punctuation:
            continue

        if (
            first_marker.isupper()
            != second_marker.isupper()
        ):
            continue

        size = max(
            a.font_size,
            b.font_size,
            1.0,
        )

        if abs(
            a.font_size - b.font_size
        ) > max(0.5, size * 0.1):
            continue

        if abs(
            a.bbox.x0 - b.bbox.x0
        ) > max(3.0, size * 0.5):
            continue

        gap = b.bbox.top - a.bbox.bottom

        if b.bbox.top <= a.bbox.top:
            continue

        if not -size * 0.2 <= gap <= size:
            continue

        if (
            min(a.bbox.x1, b.bbox.x1)
            <= max(a.bbox.x0, b.bbox.x0)
        ):
            continue

        first_roman = roman_ordinal(
            first_marker
        )

        second_roman = roman_ordinal(
            second_marker
        )

        roman_sequence = (
            first_roman is not None
            and second_roman is not None
            and 1 <= second_roman - first_roman <= 3
        )

        first_latin = latin_boundary_ordinal(
            first_marker
        )

        second_latin = latin_boundary_ordinal(
            second_marker
        )

        latin_sequence = (
            first_latin is not None
            and second_latin is not None
            and second_latin == first_latin + 1
        )

        if roman_sequence or latin_sequence:

            boundaries.add(id(previous))
            boundaries.add(id(current))

    return boundaries


def starts_list_item(text: str) -> bool:
    """Identify potential list item boundaries."""

    return bool(
        match_bullet(text)
        or LIST_PATTERN.match(text)
        or BRACKETED_NUMBER_PATTERN.match(text)
        or UNICODE_NUMBER_PATTERN.match(text)
    )


def join_lines(lines: list[StructuredLine]) -> str:
    """Join wrapped lines without losing visible characters."""

    return " ".join(
        item.line.text.strip()
        for item in lines
        if item.line.text.strip()
    )


def image_between(
    previous: StructuredLine,
    current: StructuredLine,
    images: list[ImageRegion],
) -> bool:
    """Prevent paragraph merging across image regions."""

    a = previous.line.bbox
    b = current.line.bbox

    left = min(a.x0, b.x0)
    right = max(a.x1, b.x1)

    for image in images:
        box = image.bbox

        horizontal_overlap = (
            min(right, box.x1)
            - max(left, box.x0)
        )

        if (
            horizontal_overlap > 0
            and box.bottom > a.bottom
            and box.top < b.top
        ):
            return True

    return False


def can_merge(
    previous: StructuredLine,
    current: StructuredLine,
    images: list[ImageRegion],
) -> bool:
    """Determine whether two adjacent lines form one block."""

    a = previous.line
    b = current.line

    if a.page_number != b.page_number:
        return False

    if previous.kind != current.kind:
        return False

    if previous.heading_level != current.heading_level:
        return False

    if not a.text.strip() or not b.text.strip():
        return False

    if starts_list_item(b.text):
        return False

    font_size = max(
        a.font_size,
        b.font_size,
        1.0,
    )

    if abs(a.font_size - b.font_size) > max(
        0.5,
        font_size * 0.08,
    ):
        return False

    vertical_gap = b.bbox.top - a.bbox.bottom

    if vertical_gap < -font_size * 0.2:
        return False

    if b.bbox.top <= a.bbox.top:
        return False

    horizontal_shift = abs(
        a.bbox.x0 - b.bbox.x0
    )

    if image_between(previous, current, images):
        return False

    if previous.kind == "heading":

        if previous.heading_level == 1:

            return (
                vertical_gap <= font_size * 0.8
                and horizontal_shift <= font_size * 1.5
            )

        if previous.heading_level not in (2, 3, 4):
            return False

        # Merge subordinate headings only when
        # geometry and text indicate continuation.

        if vertical_gap > font_size * 0.6:
            return False

        if horizontal_shift > max(
            4.0,
            font_size * 0.75,
        ):
            return False

        previous_text = a.text.strip()
        current_text = b.text.strip()

        if previous_text.endswith(
            (".", "!", "?", ";", ":")
        ):
            return False

        if not current_text[0].islower():
            return False

        if len(previous_text.split()) < 2:
            return False

        if len(current_text.split()) < 2:
            return False

        if abs(
            a.bold_ratio - b.bold_ratio
        ) > 0.25:
            return False

        if abs(
            a.italic_ratio - b.italic_ratio
        ) > 0.25:
            return False

        return True

    if vertical_gap > font_size * 0.85:
        return False

    previous_text = a.text.strip()
    current_text = b.text.strip()

    sentence_end = previous_text.endswith(
        (".", "!", "?", ";", ":")
    )

    signed_shift = b.bbox.x0 - a.bbox.x0

    normal_shift = max(
        4.0,
        font_size * 0.75,
    )

    overlap = (
        min(a.bbox.x1, b.bbox.x1)
        - max(a.bbox.x0, b.bbox.x0)
    )

    if overlap <= 0:
        return False

    if horizontal_shift > normal_shift:

        # Allow a wrapped paragraph to return
        # from first-line indentation.

        first_line_continuation = (
            -font_size * 3.0 <= signed_shift < 0
            and not sentence_end
            and current_text[0].islower()
            and vertical_gap <= font_size * 0.5
        )

        # Allow continuation of a list item
        # with a hanging indentation.

        list_continuation = (
            starts_list_item(previous_text)
            and 0 < signed_shift <= font_size * 3.0
            and not sentence_end
            and current_text[0].islower()
            and vertical_gap <= font_size * 0.5
        )

        if not (
            first_line_continuation
            or list_continuation
        ):
            return False

    # Short complete sentences followed by another
    # capitalized sentence may be separate instructions.

    previous_width = a.bbox.x1 - a.bbox.x0
    current_width = b.bbox.x1 - b.bbox.x0

    if (
        sentence_end
        and current_text[0].isupper()
        and len(previous_text) <= 60
        and len(current_text) <= 60
        and previous_width <= font_size * 24
        and current_width <= font_size * 24
    ):
        return False

    if (
        sentence_end
        and vertical_gap > font_size * 0.35
    ):
        return False

    return True


def build_block(
    lines: list[StructuredLine],
) -> ContentBlock:
    """Create a semantic block while retaining source lines."""

    first = lines[0]

    return ContentBlock(
        page_number=first.line.page_number,
        kind=first.kind,
        text=join_lines(lines),
        bbox=BoundingBox(
            x0=min(item.line.bbox.x0 for item in lines),
            top=min(item.line.bbox.top for item in lines),
            x1=max(item.line.bbox.x1 for item in lines),
            bottom=max(item.line.bbox.bottom for item in lines),
        ),
        lines=list(lines),
        heading_level=first.heading_level,
        font_size=first.line.font_size,
    )


def detect_hierarchical_line_boundaries(
    lines: list[StructuredLine],
) -> set[int]:
    """Protect confidently detected hierarchical items."""

    from .hierarchical_numbering import (
        detect_hierarchical_sequences,
    )

    candidates = [
        ContentBlock(
            page_number=item.line.page_number,
            kind=item.kind,
            text=item.line.text,
            bbox=item.line.bbox,
            lines=[item],
            heading_level=item.heading_level,
            font_size=item.line.font_size,
        )
        for item in lines
    ]

    boundaries = set()

    for start, end in detect_hierarchical_sequences(
        candidates
    ):
        boundaries.update(
            id(lines[index])
            for index in range(start, end)
        )

    return boundaries


def can_merge_bullet_continuation(
    current: list[StructuredLine],
    candidate: StructuredLine,
    following: StructuredLine | None,
    images: list[ImageRegion],
) -> bool:
    """Identify wrapped bullet text using the entire item."""

    from math import isfinite

    from .bullet_markers import bullet_family

    first = current[0]
    previous = current[-1]

    a = first.line
    p = previous.line
    b = candidate.line

    marker = match_bullet(a.text)

    if marker is None:
        return False

    if (
        first.kind != "paragraph"
        or candidate.kind != "paragraph"
    ):
        return False

    if not (
        a.page_number
        == p.page_number
        == b.page_number
    ):
        return False

    if starts_list_item(b.text):
        return False

    text = b.text.strip()
    previous_text = p.text.strip()

    if not text or not previous_text:
        return False

    values = []

    for line in (a, p, b):

        values.extend((
            line.font_size,
            line.bbox.x0,
            line.bbox.x1,
            line.bbox.top,
            line.bbox.bottom,
        ))

        if line.font_size <= 0:
            return False

        if line.bbox.x1 <= line.bbox.x0:
            return False

        if line.bbox.bottom <= line.bbox.top:
            return False

    if not all(isfinite(value) for value in values):
        return False

    size = max(a.font_size, p.font_size, b.font_size)

    if abs(a.font_size - b.font_size) > max(
        0.5, size * 0.08
    ):
        return False

    if abs(p.font_size - b.font_size) > max(
        0.5, size * 0.08
    ):
        return False

    if b.bbox.top <= p.bbox.top:
        return False

    gap = b.bbox.top - p.bbox.bottom

    if not -size * 0.2 <= gap <= size * 0.5:
        return False

    if image_between(previous, candidate, images):
        return False

    overlap = (
        min(p.bbox.x1, b.bbox.x1)
        - max(p.bbox.x0, b.bbox.x0)
    )

    if overlap <= 0:
        return False

    indent = b.bbox.x0 - a.bbox.x0

    tolerance = max(2.0, size * 0.3)

    if indent < -tolerance:
        return False

    if indent > size * 3.0:
        return False

    sentence_end = previous_text.endswith(
        (".", "!", "?", ";", ":")
    )

    # A hanging indentation provides strong evidence
    # that the line belongs to the current item.

    if indent > tolerance:

        if len(current) > 1:

            shift = abs(
                b.bbox.x0 - p.bbox.x0
            )

            if shift > max(4.0, size * 0.75):
                return False

        if sentence_end:
            return False

        return True

    # Returning to the marker column usually indicates
    # a new paragraph, especially after a wrapped line.

    if len(current) > 1:

        previous_indent = (
            p.bbox.x0 - a.bbox.x0
        )

        if previous_indent > tolerance:
            return False

    # Same-column continuation requires additional
    # evidence from the following bullet item.

    if sentence_end or not text[0].islower():
        return False

    if following is None:
        return False

    if following.kind != "paragraph":
        return False

    f = following.line

    if f.page_number != a.page_number:
        return False

    next_marker = match_bullet(f.text)

    if next_marker is None:
        return False

    if bullet_family(marker.group(1)) != bullet_family(
        next_marker.group(1)
    ):
        return False

    if abs(f.bbox.x0 - a.bbox.x0) > tolerance:
        return False

    if abs(f.font_size - a.font_size) > max(
        0.5, size * 0.08
    ):
        return False

    next_gap = f.bbox.top - b.bbox.bottom

    if not -size * 0.2 <= next_gap <= size:
        return False

    if image_between(candidate, following, images):
        return False

    return True


def reconstruct_blocks(
    lines: list[StructuredLine],
    images_by_page: dict[int, list[ImageRegion]] | None = None,
) -> list[ContentBlock]:
    """Merge adjacent classified lines into content blocks."""

    if not lines:
        return []

    images_by_page = images_by_page or {}

    contextual_boundaries = (
        detect_contextual_list_boundaries(lines)
    )

    contextual_boundaries.update(
        detect_hierarchical_line_boundaries(lines)
    )

    blocks: list[ContentBlock] = []
    current = [lines[0]]

    for index, item in enumerate(lines[1:], start=1):

        images = images_by_page.get(
            item.line.page_number,
            [],
        )

        following = (
            lines[index + 1]
            if index + 1 < len(lines)
            else None
        )

        if id(item) in contextual_boundaries:

            merge = False

        elif (
            current[0].kind == "paragraph"
            and match_bullet(
                current[0].line.text
            )
        ):

            merge = can_merge_bullet_continuation(
                current,
                item,
                following,
                images,
            )

        else:

            merge = can_merge(
                current[-1],
                item,
                images,
            )

        if merge:
            current.append(item)
        else:
            blocks.append(build_block(current))
            current = [item]

    if current:
        blocks.append(build_block(current))

    return blocks


def reconstruct_document_blocks(
    document: PDFDocument,
) -> list[ContentBlock]:
    """Reconstruct semantic blocks from a PDF document."""

    lines = detect_document_structure(document)

    images_by_page = {
        page.number: page.images
        for page in document.pages
    }

    return reconstruct_blocks(
        lines,
        images_by_page,
    )
