"""Detect semantic structure in reconstructed PDF lines."""

import re
from collections import Counter

from .models import (
    PDFDocument,
    TextLine,
    StructuredLine,
)

from .layout import reconstruct_document_lines


def detect_body_font_size(
    lines: list[TextLine],
) -> float:
    """Estimate the dominant body text font size."""

    sizes = Counter()

    for line in lines:
        if line.font_size <= 0:
            continue

        if not line.text.strip():
            continue

        sizes[round(line.font_size, 1)] += len(
            line.text.strip()
        )

    if not sizes:
        return 12.0

    return sizes.most_common(1)[0][0]


BULLET_PREFIX = re.compile(
    r"^\s*[•●▪◦‣–—*\-]\s+"
)

TOC_ENTRY_PATTERN = re.compile(
    r"(?:\.{3,}|…{2,}|·{3,})\s*\d{1,4}\s*$"
)

MIN_SENTENCE_LENGTH = 40
MIN_SENTENCE_WORDS = 5


def is_heading_candidate(
    line: TextLine,
    body_size: float,
) -> bool:
    """Identify potential headings conservatively."""

    text = line.text.strip()

    if not text:
        return False

    if len(text) > 200:
        return False

    if not any(char.isalpha() for char in text):
        return False

    # Bullet items and explicit contents entries
    # must not become section headings solely
    # because of their font size.

    if BULLET_PREFIX.match(text):
        return False

    if TOC_ENTRY_PATTERN.search(text):
        return False

    # Long, complete sentences are more likely
    # to represent body text. Keep short labels
    # and unusually large title candidates.

    if (
        len(text) >= MIN_SENTENCE_LENGTH
        and len(text.split()) >= MIN_SENTENCE_WORDS
        and text.endswith((".", "!", "?", ";"))
        and line.font_size < body_size * 1.6
        and line.bold_ratio < 0.85
    ):
        return False

    if line.font_size >= body_size * 1.18:
        return True

    if (
        line.bold_ratio >= 0.85
        and line.font_size >= body_size * 1.05
        and len(text) <= 100
        and not text.endswith((".", ",", ";"))
    ):
        return True

    return False


CONTENTS_LABEL_PATTERN = re.compile(
    r"^(?:оглавление|содержание|"
    r"table of contents|contents)\s*:?\s*$",
    re.IGNORECASE,
)

NUMBERED_CONTENTS_ENTRY = re.compile(
    r"^\s*(\d{1,3})[.)]\s+"
    r"(.+?)\s+(\d{1,4})\s*$"
)

MIN_CONTENTS_ENTRIES = 3


def detect_contents_entries(
    lines: list[TextLine],
) -> set[int]:
    """Detect conservative same-page contents sequences.

    Return source line identities without modifying
    or removing any original text.
    """

    detected = set()

    for index, label in enumerate(lines):

        if not CONTENTS_LABEL_PATTERN.fullmatch(
            label.text.strip()
        ):
            continue

        entries = []

        previous = label
        previous_section = None
        previous_page = None

        for line in lines[index + 1:]:

            if line.page_number != label.page_number:
                break

            match = NUMBERED_CONTENTS_ENTRY.fullmatch(
                line.text.strip()
            )

            if match is None:
                break

            section = int(match.group(1))
            title = match.group(2).strip()
            page = int(match.group(3))

            if (
                section < 1
                or page < 1
                or not any(
                    char.isalpha()
                    for char in title
                )
                or len(title) > 150
            ):
                break

            if (
                previous_section is not None
                and section != previous_section + 1
            ):
                break

            if (
                previous_page is not None
                and page < previous_page
            ):
                break

            size = max(
                previous.font_size,
                line.font_size,
                1.0,
            )

            gap = (
                line.bbox.top
                - previous.bbox.bottom
            )

            max_gap = (
                size * 3.0
                if not entries
                else size * 1.5
            )

            if gap < -size * 0.2 or gap > max_gap:
                break

            if entries:

                first = entries[0]

                if abs(
                    line.bbox.x0 - first.bbox.x0
                ) > max(5.0, size):
                    break

                if abs(
                    line.font_size - first.font_size
                ) > max(
                    0.5,
                    first.font_size * 0.1,
                ):
                    break

            entries.append(line)

            previous = line
            previous_section = section
            previous_page = page

        if len(entries) >= MIN_CONTENTS_ENTRIES:

            detected.update(
                id(line)
                for line in entries
            )

    return detected


def classify_lines(
    lines: list[TextLine],
) -> list[StructuredLine]:
    """Classify lines without discarding source content."""

    if not lines:
        return []

    body_size = detect_body_font_size(lines)

    contents_entries = detect_contents_entries(lines)

    def is_candidate(line: TextLine) -> bool:

        return (
            id(line) not in contents_entries
            and is_heading_candidate(line, body_size)
        )

    candidates = [
        line
        for line in lines
        if is_candidate(line)
    ]

    heading_sizes = sorted(
        {
            round(line.font_size, 1)
            for line in candidates
        },
        reverse=True,
    )

    title_size = None

    if heading_sizes:
        largest_size = heading_sizes[0]

        first_page = min(
            line.page_number for line in lines
        )

        first_page_lines = [
            line
            for line in lines
            if line.page_number == first_page
        ]

        if (
            largest_size >= body_size * 1.6
            and any(
                round(line.font_size, 1) == largest_size
                and is_candidate(line)
                for line in first_page_lines[:8]
            )
        ):
            title_size = largest_size

    section_sizes = [
        size
        for size in heading_sizes
        if size != title_size
    ]

    section_levels = {
        size: min(index + 2, 4)
        for index, size in enumerate(section_sizes)
    }

    result = []

    title_started = False
    title_closed = False
    previous_title = None

    first_page = min(
        line.page_number for line in lines
    )

    for line in lines:
        size = round(line.font_size, 1)

        candidate = is_candidate(line)

        if (
            candidate
            and title_size is not None
            and size == title_size
            and line.page_number == first_page
            and not title_closed
        ):
            adjacent = (
                previous_title is None
                or (
                    line.bbox.top >= previous_title.bbox.top
                    and line.bbox.top
                    - previous_title.bbox.bottom
                    <= title_size * 1.2
                )
            )

            if adjacent:
                result.append(
                    StructuredLine(
                        line=line,
                        kind="heading",
                        heading_level=1,
                    )
                )

                title_started = True
                previous_title = line
                continue

        if title_started:
            title_closed = True

        if candidate:
            result.append(
                StructuredLine(
                    line=line,
                    kind="heading",
                    heading_level=section_levels.get(
                        size,
                        2,
                    ),
                )
            )
        else:
            result.append(
                StructuredLine(
                    line=line,
                    kind="paragraph",
                    heading_level=0,
                )
            )

    return result


def detect_document_structure(
    document: PDFDocument,
) -> list[StructuredLine]:
    """Reconstruct and classify all document lines."""

    return classify_lines(
        reconstruct_document_lines(document)
    )
