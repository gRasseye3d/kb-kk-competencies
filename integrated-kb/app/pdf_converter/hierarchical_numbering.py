"""Conservative detection of hierarchical numeric markers."""

import re

from dataclasses import dataclass


HIERARCHICAL_PATTERN = re.compile(
    r"^\s*([0-9]{1,6}(?:\.[0-9]{1,6}){1,2})"
    r"\s+(\S.*?)\s*$"
)

MEASUREMENT_PATTERN = re.compile(
    r"^(?:kg|mg|g|km|cm|mm|m|ml|l|"
    r"hz|khz|mhz|gb|mb|kb|"
    r"кг|мг|г|км|см|мм|м|мл|л|"
    r"руб|коп|сек|мин|час|"
    r"usd|eur|rub|%|°c|°f)"
    r"(?:$|[\s.,;:])",
    re.IGNORECASE,
)

VERSION_PATTERN = re.compile(
    r"\b(?:release|version|bug fixes|"
    r"new features|changelog|"
    r"initial release|"
    r"версия|версии|релиз|"
    r"исправление ошибок|"
    r"исправления ошибок|"
    r"новые возможности)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class HierarchicalMarker:

    marker: str
    parts: tuple[int, ...]
    text: str

    @property
    def ordinal(self) -> int:

        return self.parts[-1]

    @property
    def depth(self) -> int:

        return len(self.parts)

    @property
    def prefix(self) -> str:

        return self.marker.rsplit(".", 1)[0]


def parse_hierarchical_marker(
    text: str,
) -> HierarchicalMarker | None:

    match = HIERARCHICAL_PATTERN.match(text)

    if match is None:
        return None

    marker, content = match.groups()

    parts = tuple(
        int(part)
        for part in marker.split(".")
    )

    # Zero components are common in version numbers.

    if any(part == 0 for part in parts):
        return None

    # Exclude likely dates.

    if (
        len(parts) == 3
        and 1 <= parts[0] <= 31
        and 1 <= parts[1] <= 12
        and 1000 <= parts[2] <= 9999
    ):
        return None

    if MEASUREMENT_PATTERN.match(content):
        return None

    if VERSION_PATTERN.search(content):
        return None

    # Require descriptive text rather than
    # a standalone value or measurement.

    if len(content.split()) < 2:
        return None

    if not content[0].isalpha():
        return None

    return HierarchicalMarker(
        marker=marker,
        parts=parts,
        text=content,
    )


def compatible_hierarchical_markers(
    previous: HierarchicalMarker,
    current: HierarchicalMarker,
) -> bool:

    if previous.depth != current.depth:
        return False

    if previous.prefix != current.prefix:
        return False

    difference = (
        current.ordinal - previous.ordinal
    )

    return 1 <= difference <= 3


def sufficient_hierarchical_evidence(
    markers: list[HierarchicalMarker],
) -> bool:

    if len(markers) < 2:
        return False

    pairs = list(
        zip(markers, markers[1:])
    )

    if not all(
        compatible_hierarchical_markers(a, b)
        for a, b in pairs
    ):
        return False

    consecutive = all(
        b.ordinal == a.ordinal + 1
        for a, b in pairs
    )

    if consecutive:
        return True

    return len(markers) >= 3


def compatible_hierarchical_geometry(
    previous,
    current,
) -> bool:
    """Check whether adjacent items share a layout."""

    from math import isfinite

    if previous.page_number != current.page_number:
        return False

    a = previous.bbox
    b = current.bbox

    values = (
        previous.font_size,
        current.font_size,
        a.x0, a.x1, a.top, a.bottom,
        b.x0, b.x1, b.top, b.bottom,
    )

    if not all(isfinite(value) for value in values):
        return False

    if previous.font_size <= 0:
        return False

    if current.font_size <= 0:
        return False

    if a.x1 <= a.x0 or a.bottom <= a.top:
        return False

    if b.x1 <= b.x0 or b.bottom <= b.top:
        return False

    size = max(
        previous.font_size,
        current.font_size,
        1.0,
    )

    if abs(
        previous.font_size - current.font_size
    ) > max(0.5, size * 0.1):
        return False

    if abs(a.x0 - b.x0) > max(
        3.0,
        size * 0.5,
    ):
        return False

    if b.top <= a.top:
        return False

    gap = b.top - a.bottom

    if not -size * 0.2 <= gap <= size:
        return False

    if min(a.x1, b.x1) <= max(a.x0, b.x0):
        return False

    return True


def detect_hierarchical_sequences(
    blocks,
) -> list[tuple[int, int]]:
    """Return half-open ranges of confident sequences."""

    detected = []

    candidates = [
        parse_hierarchical_marker(block.text)
        if block.kind == "paragraph"
        else None
        for block in blocks
    ]

    index = 0

    while index < len(blocks):

        first = candidates[index]

        if first is None:
            index += 1
            continue

        markers = [first]

        next_index = index + 1

        while next_index < len(blocks):

            candidate = candidates[next_index]

            if candidate is None:
                break

            if not compatible_hierarchical_markers(
                markers[-1],
                candidate,
            ):
                break

            if not compatible_hierarchical_geometry(
                blocks[next_index - 1],
                blocks[next_index],
            ):
                break

            markers.append(candidate)

            next_index += 1

        if sufficient_hierarchical_evidence(markers):

            detected.append(
                (index, next_index)
            )

            index = next_index

        else:

            index += 1

    return detected
