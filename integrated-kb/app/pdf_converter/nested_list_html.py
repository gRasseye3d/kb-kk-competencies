"""Render nested PDF list trees as semantic HTML."""

import re

from dataclasses import replace

from .models import ListBlock
from .html_builder import render_list
from .nested_list_tree import NestedItem
from .bullet_markers import bullet_family


def compatible_siblings(
    previous: NestedItem,
    current: NestedItem,
) -> bool:
    """Check whether sibling items can share a list."""

    if previous.list_type != current.list_type:
        return False

    if previous.depth != current.depth:
        return False

    if (
        previous.item.source.page_number
        != current.item.source.page_number
    ):
        return False

    if current.list_type == "unordered":

        return (
            bullet_family(previous.item.marker)
            == bullet_family(current.item.marker)
        )

    if previous.marker_style != current.marker_style:
        return False

    a = previous.item.ordinal
    b = current.item.ordinal

    return (
        a is not None
        and b is not None
        and 1 <= b - a <= 10
    )


def group_siblings(
    nodes: list[NestedItem],
) -> list[list[NestedItem]]:
    """Split siblings into compatible consecutive groups."""

    groups = []

    for node in nodes:

        if (
            groups
            and compatible_siblings(
                groups[-1][-1],
                node,
            )
        ):
            groups[-1].append(node)

        else:
            groups.append([node])

    return groups


def render_group(
    nodes: list[NestedItem],
) -> str:
    """Render one sibling group and its child lists."""

    if not nodes:
        return ""

    first = nodes[0]

    style = first.marker_style

    if first.list_type == "unordered":

        markers = {
            node.item.marker
            for node in nodes
        }

        if len(markers) > 1:
            style = "mixed-bullets"

    block = ListBlock(
        page_number=first.item.source.page_number,
        list_type=first.list_type,
        items=[
            replace(node.item, depth=1)
            for node in nodes
        ],
        start=first.item.ordinal,
        marker_style=style,
    )

    flat_html = render_list(block)

    # Existing renderer produces one closing LI
    # for each flat item.
    endings = list(
        re.finditer(r"</li>", flat_html)
    )

    if len(endings) != len(nodes):

        raise ValueError(
            "Unexpected flat list HTML structure"
        )

    parts = []
    cursor = 0

    for node, ending in zip(
        nodes,
        endings,
        strict=True,
    ):

        parts.append(
            flat_html[cursor:ending.start()]
        )

        if node.children:

            parts.append(
                render_nested_list(node.children)
            )

        parts.append("</li>")

        cursor = ending.end()

    parts.append(flat_html[cursor:])

    return "".join(parts)


def render_nested_list(
    nodes: list[NestedItem],
) -> str:
    """Render sibling groups in original source order."""

    return "\n".join(
        render_group(group)
        for group in group_siblings(nodes)
    )
