"""Detect and reconstruct lists from PDF content blocks."""

import re

from .models import (
    ContentBlock,
    ListItem,
    ListBlock,
    PDFDocument,
)

from .paragraphs import (
    reconstruct_document_blocks,
    roman_ordinal,
    CONTEXTUAL_MARKER_PATTERN,
)


from .bullet_markers import (
    BULLET_PATTERN,
    bullet_family,
)
from .bullet_markers import match_bullet

NUMBER_PATTERN = re.compile(
    r"^\s*(\d+(?:\.\d+)*)([.)])\s+(.+)$"
)

LETTER_PATTERN = re.compile(
    r"^\s*([A-Z]{1,2}|[a-z]{1,2}|[А-Яа-яЁё])([.)])\s+(.+)$"
)


LATIN_ALPHABET = "abcdefghijklmnopqrstuvwxyz"

CYRILLIC_ALPHABET = (
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
)


def alphabetic_ordinal(
    letters: str,
    alphabet: str,
) -> int:
    """Convert alphabetic markers to positive ordinals."""

    value = 0

    for letter in letters.lower():

        value = (
            value * len(alphabet)
            + alphabet.index(letter)
            + 1
        )

    return value


from .paragraphs import (
    BRACKETED_NUMBER_PATTERN,
    UNICODE_NUMBER_MARKERS,
    UNICODE_NUMBER_PATTERN,
)


def parse_list_item(
    block: ContentBlock,
) -> tuple[str, str, ListItem] | None:
    """Parse a potential list item and preserve its marker."""

    if block.kind != "paragraph":
        return None

    text = block.text.strip()

    match = match_bullet(text)

    if match:
        marker, content = match.groups()

        return (
            "unordered",
            marker,
            ListItem(
                marker=marker,
                text=content,
                source=block,
            ),
        )

    unicode_number = UNICODE_NUMBER_PATTERN.match(text)

    if unicode_number:

        marker, content = unicode_number.groups()

        style, ordinal = UNICODE_NUMBER_MARKERS[marker]

        return (
            "ordered",
            style,
            ListItem(
                marker=marker,
                text=content,
                source=block,
                ordinal=ordinal,
                depth=1,
            ),
        )

    bracketed = BRACKETED_NUMBER_PATTERN.match(text)

    if bracketed:

        marker, content = bracketed.groups()

        ordinal = int(marker[1:-1])

        style = (
            "parenthesized"
            if marker.startswith("(")
            else "square-bracketed"
        )

        return (
            "ordered",
            style,
            ListItem(
                marker=marker,
                text=content,
                source=block,
                ordinal=ordinal,
                depth=1,
            ),
        )

    match = NUMBER_PATTERN.match(text)

    if match:
        number, punctuation, content = match.groups()

        parts = number.split(".")

        if any(len(part) > 6 for part in parts):
            return None

        ordinal = int(parts[-1])

        return (
            "ordered",
            punctuation,
            ListItem(
                marker=number + punctuation,
                text=content,
                source=block,
                ordinal=ordinal,
                depth=len(parts),
            ),
        )

    match = LETTER_PATTERN.match(text)

    if match:
        letter, punctuation, content = match.groups()

        lower = letter.lower()

        if all(
            char in LATIN_ALPHABET
            for char in lower
        ):
            alphabet = LATIN_ALPHABET
            style = "latin"
        elif lower in CYRILLIC_ALPHABET:
            alphabet = CYRILLIC_ALPHABET
            style = "cyrillic"
        else:
            return None

        case = "upper" if letter.isupper() else "lower"

        return (
            "alphabetic",
            f"{style}-{case}-{punctuation}",
            ListItem(
                marker=letter + punctuation,
                text=content,
                source=block,
                ordinal=alphabetic_ordinal(
                    lower,
                    alphabet,
                ),
            ),
        )

    return None


def compatible_items(
    previous: ListItem,
    current: ListItem,
    list_type: str,
) -> bool:
    """Check whether two items belong to one list."""

    a = previous.source
    b = current.source

    if a.page_number != b.page_number:
        return False

    if previous.depth != current.depth:
        return False

    font_size = max(
        a.font_size,
        b.font_size,
        1.0,
    )

    if abs(a.font_size - b.font_size) > max(
        0.5,
        font_size * 0.1,
    ):
        return False

    if abs(a.bbox.x0 - b.bbox.x0) > max(
        5.0,
        font_size * 0.8,
    ):
        return False

    vertical_gap = b.bbox.top - a.bbox.bottom

    if vertical_gap < -font_size * 0.2:
        return False

    if vertical_gap > font_size * 3.0:
        return False

    if list_type == "unordered":
        return True

    if previous.ordinal is None:
        return False

    if current.ordinal is None:
        return False

    if list_type == "ordered":

        # Preserve small forward numbering gaps.
        # Repeated and decreasing numbers remain
        # boundaries between independent lists.

        difference = (
            current.ordinal - previous.ordinal
        )

        if not 1 <= difference <= 10:
            return False

        # Nonconsecutive items require tighter
        # geometry than ordinary consecutive items.

        if difference > 1:

            if vertical_gap > font_size:
                return False

            if abs(a.bbox.x0 - b.bbox.x0) > max(
                3.0,
                font_size * 0.5,
            ):
                return False

    elif list_type == "alphabetic":

        difference = (
            current.ordinal - previous.ordinal
        )

        if not 1 <= difference <= 3:
            return False

        extended = (
            len(previous.marker[:-1]) > 1
            or len(current.marker[:-1]) > 1
        )

        if extended and difference != 1:
            return False

        if difference > 1 or extended:

            if vertical_gap > font_size:
                return False

            if abs(a.bbox.x0 - b.bbox.x0) > max(
                3.0,
                font_size * 0.5,
            ):
                return False

    elif current.ordinal != previous.ordinal + 1:
        return False

    if previous.depth > 1:
        previous_prefix = (
            previous.marker[:-1].split(".")[:-1]
        )

        current_prefix = (
            current.marker[:-1].split(".")[:-1]
        )

        if previous_prefix != current_prefix:
            return False

    return True



def parse_roman_item(
    block: ContentBlock,
) -> tuple[str, str, ListItem] | None:
    """Parse a canonical Roman marker without classifying its context."""

    if block.kind != "paragraph":
        return None

    match = CONTEXTUAL_MARKER_PATTERN.match(
        block.text.strip()
    )

    if match is None:
        return None

    marker, punctuation, content = match.groups()

    ordinal = roman_ordinal(marker)

    if ordinal is None:
        return None

    case = "upper" if marker.isupper() else "lower"

    return (
        "roman",
        f"roman-{case}-{punctuation}",
        ListItem(
            marker=marker + punctuation,
            text=content,
            source=block,
            ordinal=ordinal,
            depth=1,
        ),
    )


def compatible_roman_items(
    previous: ListItem,
    current: ListItem,
) -> bool:
    """Require increasing Roman numbering and tight geometry."""

    if previous.ordinal is None:
        return False

    if current.ordinal is None:
        return False

    difference = current.ordinal - previous.ordinal

    if not 1 <= difference <= 3:
        return False

    if not compatible_items(
        previous,
        current,
        "unordered",
    ):
        return False

    a = previous.source
    b = current.source

    size = max(
        a.font_size,
        b.font_size,
        1.0,
    )

    if b.bbox.top <= a.bbox.top:
        return False

    if b.bbox.top - a.bbox.bottom > size:
        return False

    if abs(a.bbox.x0 - b.bbox.x0) > max(
        3.0,
        size * 0.5,
    ):
        return False

    if (
        min(a.bbox.x1, b.bbox.x1)
        <= max(a.bbox.x0, b.bbox.x0)
    ):
        return False

    return True


def detect_roman_lists(
    blocks: list[ContentBlock],
) -> dict[int, tuple[ListBlock, int]]:
    """Recognize Roman sequences before alphabetic grouping."""

    detected = {}

    index = 0

    while index < len(blocks):

        parsed = parse_roman_item(
            blocks[index]
        )

        if parsed is None:
            index += 1
            continue

        _, style, first = parsed

        items = [first]

        next_index = index + 1

        while next_index < len(blocks):

            candidate = parse_roman_item(
                blocks[next_index]
            )

            if candidate is None:
                break

            _, next_style, item = candidate

            if next_style != style:
                break

            if not compatible_roman_items(
                items[-1],
                item,
            ):
                break

            items.append(item)

            next_index += 1

        # Single-letter markers alone are ambiguous.
        # Require a multi-letter canonical Roman numeral.

        has_extended_marker = any(
            len(item.marker[:-1]) > 1
            for item in items
        )

        has_consecutive_pair = any(
            current.ordinal == previous.ordinal + 1
            for previous, current in zip(
                items,
                items[1:],
            )
        )

        sufficient_evidence = (
            len(items) >= 2
            and has_extended_marker
            and (
                has_consecutive_pair
                or len(items) >= 3
            )
        )

        if not sufficient_evidence:
            index += 1
            continue

        detected[index] = (
            ListBlock(
                page_number=first.source.page_number,
                list_type="roman",
                items=items,
                start=first.ordinal,
                marker_style=style,
            ),
            next_index,
        )

        index = next_index

    return detected


def compatible_mixed_bullets(
    previous: ListItem,
    current: ListItem,
) -> bool:
    """Require strong evidence for mixed bullet lists."""

    from math import isfinite

    family = bullet_family(previous.marker)

    if family is None:
        return False

    if family != bullet_family(current.marker):
        return False

    a = previous.source
    b = current.source

    if a.page_number != b.page_number:
        return False

    if previous.depth != current.depth:
        return False

    values = (
        a.font_size,
        b.font_size,
        a.bbox.x0,
        a.bbox.x1,
        a.bbox.top,
        a.bbox.bottom,
        b.bbox.x0,
        b.bbox.x1,
        b.bbox.top,
        b.bbox.bottom,
    )

    if not all(isfinite(value) for value in values):
        return False

    if a.font_size <= 0 or b.font_size <= 0:
        return False

    for box in (a.bbox, b.bbox):

        if box.x1 <= box.x0:
            return False

        if box.bottom <= box.top:
            return False

    size = max(a.font_size, b.font_size, 1.0)

    if abs(a.font_size - b.font_size) > max(
        0.5, size * 0.1
    ):
        return False

    if abs(a.bbox.x0 - b.bbox.x0) > max(
        3.0, size * 0.5
    ):
        return False

    if b.bbox.top <= a.bbox.top:
        return False

    gap = b.bbox.top - a.bbox.bottom

    if not -size * 0.2 <= gap <= size:
        return False

    overlap = (
        min(a.bbox.x1, b.bbox.x1)
        - max(a.bbox.x0, b.bbox.x0)
    )

    return overlap > 0


def _reconstruct_standard_lists(
    blocks: list[ContentBlock],
) -> list[ContentBlock | ListBlock]:
    """Group consecutive list items without losing source blocks."""

    result: list[ContentBlock | ListBlock] = []

    roman_lists = detect_roman_lists(blocks)

    index = 0

    while index < len(blocks):

        if index in roman_lists:

            roman_list, next_index = roman_lists[index]

            result.append(roman_list)

            index = next_index

            continue

        parsed = parse_list_item(blocks[index])

        if parsed is None:
            result.append(blocks[index])
            index += 1
            continue

        list_type, marker_style, first_item = parsed

        items = [first_item]

        next_index = index + 1

        while next_index < len(blocks):

            if next_index in roman_lists:
                break

            candidate = parse_list_item(
                blocks[next_index]
            )

            if candidate is None:
                break

            next_type, next_style, next_item = candidate

            if next_type != list_type:
                break

            if next_style != items[-1].marker and (
                list_type == "unordered"
            ):

                if not compatible_mixed_bullets(
                    items[-1],
                    next_item,
                ):
                    break

            elif (
                list_type != "unordered"
                and next_style != marker_style
            ):
                break

            if not compatible_items(
                items[-1],
                next_item,
                list_type,
            ):
                break

            if (
                list_type == "unordered"
                and next_item.marker != first_item.marker
            ):
                marker_style = "mixed-bullets"

            items.append(next_item)
            next_index += 1

        if len(items) < 2:
            result.append(blocks[index])
            index += 1
            continue

        result.append(
            ListBlock(
                page_number=first_item.source.page_number,
                list_type=list_type,
                items=items,
                start=first_item.ordinal,
                marker_style=marker_style,
            )
        )

        index = next_index

    return result


def reconstruct_document_lists(
    document: PDFDocument,
) -> list[ContentBlock | ListBlock]:
    """Reconstruct lists from an extracted PDF document."""

    return reconstruct_lists(
        reconstruct_document_blocks(document)
    )


def reconstruct_hierarchical_lists(
    blocks,
):
    """Build lists only from contextual sequences."""

    from .hierarchical_numbering import (
        detect_hierarchical_sequences,
        parse_hierarchical_marker,
    )

    sequences = detect_hierarchical_sequences(
        blocks
    )

    result = {}

    for start, end in sequences:

        items = []

        for block in blocks[start:end]:

            marker = parse_hierarchical_marker(
                block.text
            )

            if marker is None:
                raise ValueError(
                    "Invalid hierarchical sequence"
                )

            items.append(
                ListItem(
                    marker=marker.marker,
                    text=marker.text,
                    source=block,
                    ordinal=marker.ordinal,
                    depth=marker.depth,
                )
            )

        result[start] = (
            ListBlock(
                page_number=blocks[start].page_number,
                list_type="ordered",
                items=items,
                start=items[0].ordinal,
                marker_style="hierarchical-no-dot",
            ),
            end,
        )

    return result


def _reconstruct_existing_lists(blocks):
    """Combine standard and contextual numeric lists."""

    hierarchical = reconstruct_hierarchical_lists(
        blocks
    )

    if not hierarchical:
        return _reconstruct_standard_lists(blocks)

    result = []

    cursor = 0

    for start, (block, end) in sorted(
        hierarchical.items()
    ):

        if cursor < start:

            result.extend(
                _reconstruct_standard_lists(
                    blocks[cursor:start]
                )
            )

        result.append(block)

        cursor = end

    if cursor < len(blocks):

        result.extend(
            _reconstruct_standard_lists(
                blocks[cursor:]
            )
        )

    return result


def reconstruct_lists(blocks):
    """Restore nested lists with conservative flat fallback."""

    from .nested_lists import compatible_geometry

    from .nested_list_tree import (
        build_nested_tree,
        flatten_tree,
    )

    result = []
    pending = []
    cursor = 0

    def flush_pending():

        if pending:

            result.extend(
                _reconstruct_existing_lists(pending)
            )

            pending.clear()

    while cursor < len(blocks):

        first = blocks[cursor]

        if parse_list_item(first) is None:

            pending.append(first)
            cursor += 1
            continue

        end = cursor + 1

        while end < len(blocks):

            current = blocks[end]

            if parse_list_item(current) is None:
                break

            if not compatible_geometry(
                blocks[end - 1],
                current,
            ):
                break

            end += 1

        candidates = blocks[cursor:end]

        tree = build_nested_tree(candidates)

        # Require at least two root items and two
        # nested items before changing list structure.
        # Ambiguous or isolated candidates retain
        # their previous representation.

        if tree.accepted:

            flattened = flatten_tree(tree.roots)

            root_count = len(tree.roots)

            nested_count = sum(
                node.depth > 1
                for node in flattened
            )

            if root_count >= 2 and nested_count >= 2:

                flush_pending()

                first_node = tree.roots[0]

                result.append(
                    ListBlock(
                        page_number=first.page_number,
                        list_type=first_node.list_type,
                        items=[
                            node.item
                            for node in flattened
                        ],
                        start=first_node.item.ordinal,
                        marker_style=first_node.marker_style,
                        nested_items=tree.roots,
                    )
                )

                cursor = end
                continue

        pending.extend(candidates)
        cursor = end

    flush_pending()

    return result
