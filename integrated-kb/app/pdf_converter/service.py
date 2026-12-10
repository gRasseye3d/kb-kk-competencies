"""Coordinate PDF extraction and HTML generation."""

from pathlib import Path

from .extractor import extract_document

from .models import (
    ContentBlock,
    ListBlock,
    ConversionResult,
)

from .reading_order import restore_document_order
from .paragraphs import reconstruct_blocks
from .lists import reconstruct_lists

from .html_builder import (
    render_content_block,
    render_list,
    render_image_placeholder,
)


def convert_pdf(
    source: str | Path,
) -> ConversionResult:

    document = extract_document(source)

    ordered_pages = restore_document_order(
        document,
        remove_page_furniture=False,
    )

    warnings = list(document.warnings)

    pages = {
        page.number: page
        for page in document.pages
    }

    title = document.title.strip()

    title_from_heading = False

    html_parts = []

    text_block_count = 0
    list_count = 0
    image_region_count = 0

    for ordered in ordered_pages:

        page = pages[ordered.page_number]

        blocks = reconstruct_blocks(
            ordered.lines,
            {page.number: page.images},
        )

        text_block_count += len(blocks)

        for block in blocks:

            if (
                block.kind == "heading"
                and block.heading_level == 1
                and not title_from_heading
            ):
                title = block.text
                title_from_heading = True

        # Preserve image positions before grouping lists.
        events = []

        for index, block in enumerate(blocks):

            events.append((
                block.bbox.top,
                block.bbox.x0,
                0,
                index,
                block,
            ))

        for index, image in enumerate(page.images):

            events.append((
                image.bbox.top,
                image.bbox.x0,
                1,
                index,
                image,
            ))

        # Image-rich pages use visual order.
        # Text-only pages retain restored reading order.
        if page.images:

            events.sort(
                key=lambda event: event[:4]
            )

        pending = []

        def flush_text():

            nonlocal list_count

            for item in reconstruct_lists(pending):

                if isinstance(item, ListBlock):

                    html_parts.append(
                        render_list(item)
                    )

                    list_count += 1

                else:

                    html_parts.append(
                        render_content_block(item)
                    )

            pending.clear()

        for _, _, kind, _, item in events:

            if kind == 0:

                pending.append(item)

            else:

                flush_text()

                image_region_count += 1

                html_parts.append(
                    render_image_placeholder(
                        item,
                        page.number,
                        image_region_count,
                    )
                )

        flush_text()

    if not title:
        title = Path(document.filename).stem

    if image_region_count:

        warnings.append(
            f"Обнаружено областей изображений: "
            f"{image_region_count}. "
            "Пока отображаются заглушки."
        )

    warnings.append(
        "Предварительная текстовая конвертация: "
        "таблицы, OCR и извлечение изображений "
        "ещё не реализованы."
    )

    return ConversionResult(
        filename=document.filename,
        title=title,
        page_count=document.page_count,
        html="\n".join(html_parts),
        warnings=warnings,
        text_block_count=text_block_count,
        list_count=list_count,
        image_region_count=image_region_count,
    )
