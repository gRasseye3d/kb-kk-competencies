"""Build a lossless tree of geometrically nested list items."""

from dataclasses import dataclass, field

from .models import ContentBlock, ListItem

from .lists import parse_list_item

from .nested_lists import (
    MAX_NESTING_DEPTH,
    analyze_nesting,
)


@dataclass(slots=True)
class NestedItem:
    """A source list item and its nested children."""

    item: ListItem
    list_type: str
    marker_style: str
    depth: int

    children: list["NestedItem"] = field(
        default_factory=list
    )


@dataclass(slots=True)
class NestedListResult:
    """Result of conservative list tree reconstruction."""

    accepted: bool

    roots: list[NestedItem] = field(
        default_factory=list
    )

    reason: str = ""


def flatten_tree(
    roots: list[NestedItem],
) -> list[NestedItem]:
    """Return all items in original document order."""

    result = []

    for node in roots:

        result.append(node)

        result.extend(
            flatten_tree(node.children)
        )

    return result


def build_nested_tree(
    blocks: list[ContentBlock],
) -> NestedListResult:
    """Build a nested tree without modifying source data."""

    geometry = analyze_nesting(blocks)

    if not geometry.accepted:

        return NestedListResult(
            False,
            reason=geometry.reason,
        )

    parsed = []

    for block in blocks:

        candidate = parse_list_item(block)

        if candidate is None:

            return NestedListResult(
                False,
                reason="unrecognized-marker",
            )

        list_type, style, item = candidate

        # Numeric marker depth is not geometric depth.
        # Preserve ambiguous hierarchical numbering
        # through the existing reconstruction path.
        if item.depth != 1:

            return NestedListResult(
                False,
                reason="hierarchical-marker",
            )

        if (
            item.ordinal is not None
            and item.ordinal < 1
        ):

            return NestedListResult(
                False,
                reason="invalid-ordinal",
            )

        parsed.append(
            (list_type, style, item)
        )

    roots = []
    stack = []

    for candidate, depth in zip(
        parsed,
        geometry.depths,
        strict=True,
    ):

        list_type, style, item = candidate

        if not 1 <= depth <= MAX_NESTING_DEPTH:

            return NestedListResult(
                False,
                reason="invalid-depth",
            )

        if depth > len(stack) + 1:

            return NestedListResult(
                False,
                reason="missing-parent",
            )

        node = NestedItem(
            item=item,
            list_type=list_type,
            marker_style=style,
            depth=depth,
        )

        stack = stack[:depth - 1]

        if depth == 1:

            roots.append(node)

        else:

            stack[-1].children.append(node)

        stack.append(node)

    flattened = flatten_tree(roots)

    if len(flattened) != len(blocks):

        return NestedListResult(
            False,
            reason="item-count-mismatch",
        )

    if any(
        node.item.source is not block
        for node, block in zip(
            flattened,
            blocks,
            strict=True,
        )
    ):

        return NestedListResult(
            False,
            reason="source-order-mismatch",
        )

    return NestedListResult(
        accepted=True,
        roots=roots,
        reason="nested-tree",
    )
