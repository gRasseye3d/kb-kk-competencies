"""Conservative geometric analysis of nested PDF lists."""

from dataclasses import dataclass
from math import isfinite

from .models import ContentBlock


MAX_NESTING_DEPTH = 3

MIN_ALIGNMENT_TOLERANCE = 3.0
ALIGNMENT_FONT_RATIO = 0.4

MIN_INDENT_RATIO = 1.2
MAX_INDENT_RATIO = 4.0

MAX_VERTICAL_GAP_RATIO = 2.0
MAX_FONT_DIFFERENCE_RATIO = 0.1


@dataclass(frozen=True, slots=True)
class NestingAnalysis:
    """Result of geometric list nesting analysis."""

    accepted: bool
    depths: tuple[int, ...] = ()
    anchors: tuple[float, ...] = ()
    reason: str = ""


def valid_geometry(block: ContentBlock) -> bool:
    """Reject invalid or unsupported source geometry."""

    box = block.bbox

    values = (
        block.font_size,
        box.x0,
        box.x1,
        box.top,
        box.bottom,
    )

    return (
        block.kind == "paragraph"
        and bool(block.text.strip())
        and all(isfinite(value) for value in values)
        and block.font_size > 0
        and box.x1 > box.x0
        and box.bottom > box.top
    )


def compatible_geometry(
    previous: ContentBlock,
    current: ContentBlock,
) -> bool:
    """Check whether adjacent items share one layout."""

    if not (
        valid_geometry(previous)
        and valid_geometry(current)
    ):
        return False

    if previous.page_number != current.page_number:
        return False

    size = max(
        previous.font_size,
        current.font_size,
    )

    if abs(
        previous.font_size - current.font_size
    ) > max(
        0.5,
        size * MAX_FONT_DIFFERENCE_RATIO,
    ):
        return False

    a = previous.bbox
    b = current.bbox

    if b.top <= a.top:
        return False

    gap = b.top - a.bottom

    if not (
        -size * 0.2
        <= gap
        <= size * MAX_VERTICAL_GAP_RATIO
    ):
        return False

    return min(a.x1, b.x1) > max(a.x0, b.x0)


def analyze_nesting(
    blocks: list[ContentBlock],
) -> NestingAnalysis:
    """Infer indentation levels without modifying source blocks.

    Input must contain consecutive potential list items.
    Marker semantics are validated by the reconstruction layer.
    """

    if len(blocks) < 2:
        return NestingAnalysis(
            False,
            reason="insufficient-items",
        )

    if not all(
        valid_geometry(block)
        for block in blocks
    ):
        return NestingAnalysis(
            False,
            reason="invalid-geometry",
        )

    anchors = [blocks[0].bbox.x0]
    depths = [1]

    for previous, current in zip(
        blocks,
        blocks[1:],
    ):

        if not compatible_geometry(
            previous,
            current,
        ):
            return NestingAnalysis(
                False,
                reason="incompatible-geometry",
            )

        size = max(
            previous.font_size,
            current.font_size,
        )

        tolerance = max(
            MIN_ALIGNMENT_TOLERANCE,
            size * ALIGNMENT_FONT_RATIO,
        )

        position = current.bbox.x0

        matches = [
            index
            for index, anchor in enumerate(anchors)
            if abs(position - anchor) <= tolerance
        ]

        if len(matches) > 1:
            return NestingAnalysis(
                False,
                reason="ambiguous-alignment",
            )

        if matches:

            level = matches[0] + 1

            if level > depths[-1] + 1:
                return NestingAnalysis(
                    False,
                    reason="skipped-level",
                )

            depths.append(level)

            continue

        previous_level = depths[-1]
        parent_anchor = anchors[previous_level - 1]

        indent = position - parent_anchor

        if not (
            size * MIN_INDENT_RATIO
            <= indent
            <= size * MAX_INDENT_RATIO
        ):
            return NestingAnalysis(
                False,
                reason="ambiguous-indentation",
            )

        if previous_level >= MAX_NESTING_DEPTH:
            return NestingAnalysis(
                False,
                reason="maximum-depth-exceeded",
            )

        if previous_level != len(anchors):
            return NestingAnalysis(
                False,
                reason="conflicting-level-anchor",
            )

        anchors.append(position)
        depths.append(previous_level + 1)

    if max(depths) == 1:
        return NestingAnalysis(
            False,
            reason="flat-list",
        )

    return NestingAnalysis(
        accepted=True,
        depths=tuple(depths),
        anchors=tuple(anchors),
        reason="nested-geometry",
    )
