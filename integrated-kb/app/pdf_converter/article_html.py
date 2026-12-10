"""Render unified article structures as semantic HTML."""

import re

from html import escape

from .article_builder import ArticleStructure
from .image_captions import detect_image_captions

from .models import (
    ContentBlock,
    ListBlock,
    TableRegion,
)

from .image_optimizer import ImagePlacement

from .html_builder import (
    render_content_block,
    render_block_text,
    render_list,
)

from .table_html import render_table
from .table_headers import detect_first_row_header


def render_image(
    image: ImagePlacement,
    caption: ContentBlock | None = None,
    *,
    caption_position: str = "below",
) -> str:

    if not re.fullmatch(
        r"[0-9a-f]{64}\.png",
        image.asset_filename,
    ):
        raise ValueError(
            "Invalid image asset filename"
        )

    if (
        image.width <= 0
        or image.height <= 0
        or image.page_number <= 0
        or image.image_number <= 0
    ):
        raise ValueError(
            "Invalid image placement"
        )

    source = escape(
        f"images/{image.asset_filename}",
        quote=True,
    )

    description = escape(
        f"Изображение {image.image_number} "
        f"из исходного PDF, "
        f"страница {image.page_number}",
        quote=True,
    )

    image_html = (
        f'<img src="{source}" '
        f'alt="{description}" '
        f'width="{image.width}" '
        f'height="{image.height}" '
        'loading="lazy">'
    )

    if caption_position not in ("above", "below"):
        raise ValueError("Invalid caption position")

    caption_html = ""

    if caption is not None:
        caption_html = (
            "<figcaption>"
            + render_block_text(caption)
            + "</figcaption>"
        )

    if caption_position == "above":
        content = caption_html + image_html
    else:
        content = image_html + caption_html

    return (
        '<figure class="pdf-image">'
        + content
        + "</figure>"
    )


def render_article(
    article: ArticleStructure,
) -> str:

    parts = []

    associations = detect_image_captions(article.blocks)

    captions_by_image = {
        item.image_index: item
        for item in associations
    }

    caption_indices = {
        item.caption_index
        for item in associations
    }

    for index, block in enumerate(article.blocks):

        if index in caption_indices:
            continue

        content = block.content

        if (
            block.kind in (
                "heading",
                "paragraph",
            )
            and isinstance(
                content, ContentBlock
            )
        ):

            parts.append(
                render_content_block(content)
            )

        elif (
            block.kind == "list"
            and isinstance(
                content, ListBlock
            )
        ):

            parts.append(
                render_list(content)
            )

        elif (
            block.kind == "table"
            and isinstance(
                content, TableRegion
            )
        ):

            parts.append(
                render_table(
                    content,
                    first_row_header=detect_first_row_header(
                        content
                    ),
                )
            )

        elif (
            block.kind == "image"
            and isinstance(
                content, ImagePlacement
            )
        ):

            association = captions_by_image.get(index)

            if association is None:
                parts.append(render_image(content))
            else:
                caption = article.blocks[
                    association.caption_index
                ].content

                parts.append(
                    render_image(
                        content,
                        caption,
                        caption_position=association.position,
                    )
                )

        else:

            raise ValueError(
                "Unsupported article block"
            )

    return "\n".join(parts)
