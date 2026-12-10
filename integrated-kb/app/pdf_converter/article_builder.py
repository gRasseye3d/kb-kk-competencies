"""Combine text, tables and images into ordered article blocks."""

from dataclasses import dataclass, field

from .models import (
    BoundingBox,
    PDFDocument,
    StructuredLine,
    ContentBlock,
    ListBlock,
    TableRegion,
)

from .image_optimizer import ImagePlacement

from .reading_order import restore_document_order
from .paragraphs import reconstruct_blocks
from .lists import reconstruct_lists
from .table_filter import filter_table_text


@dataclass(slots=True)
class ArticleBlock:
    page_number: int
    kind: str
    bbox: BoundingBox
    content: (
        ContentBlock
        | ListBlock
        | TableRegion
        | ImagePlacement
    )


@dataclass(slots=True)
class ArticleStructure:
    filename: str
    title: str
    page_count: int
    blocks: list[ArticleBlock] = field(
        default_factory=list
    )
    warnings: list[str] = field(
        default_factory=list
    )
    source_line_count: int = 0
    preserved_line_count: int = 0
    replaced_table_line_count: int = 0
    table_count: int = 0
    image_count: int = 0


def union_bbox(
    boxes: list[BoundingBox],
) -> BoundingBox:

    if not boxes:
        raise ValueError(
            "Cannot combine empty bounding boxes"
        )

    return BoundingBox(
        x0=min(box.x0 for box in boxes),
        top=min(box.top for box in boxes),
        x1=max(box.x1 for box in boxes),
        bottom=max(box.bottom for box in boxes),
    )


def build_text_blocks(
    lines: list[StructuredLine],
) -> list[ArticleBlock]:

    if not lines:
        return []

    result = []

    blocks = reconstruct_blocks(lines)

    for item in reconstruct_lists(blocks):

        if isinstance(item, ListBlock):

            bbox = union_bbox([
                entry.source.bbox
                for entry in item.items
            ])

            result.append(
                ArticleBlock(
                    page_number=item.page_number,
                    kind="list",
                    bbox=bbox,
                    content=item,
                )
            )

        else:

            result.append(
                ArticleBlock(
                    page_number=item.page_number,
                    kind=item.kind,
                    bbox=item.bbox,
                    content=item,
                )
            )

    return result


def build_article_structure(
    document: PDFDocument,
    tables: list[TableRegion],
    images: list[ImagePlacement],
) -> ArticleStructure:

    ordered_pages = restore_document_order(
        document,
        remove_page_furniture=False,
    )

    all_lines = [
        line
        for page in ordered_pages
        for line in page.lines
    ]

    filtered = filter_table_text(
        all_lines,
        tables,
    )

    result = ArticleStructure(
        filename=document.filename,
        title=document.title.strip(),
        page_count=document.page_count,
        warnings=(
            list(document.warnings)
            + list(filtered.warnings)
        ),
        source_line_count=len(all_lines),
        preserved_line_count=len(filtered.lines),
        replaced_table_line_count=len(
            filtered.excluded
        ),
        table_count=len(filtered.tables),
        image_count=len(images),
    )

    valid_pages = {
        page.number
        for page in document.pages
    }

    for image in images:

        if image.page_number not in valid_pages:
            raise ValueError(
                "Image references an unknown page"
            )

    for table in tables:

        if table.page_number not in valid_pages:
            raise ValueError(
                "Table references an unknown page"
            )

    retained_ids = {
        id(line)
        for line in filtered.lines
    }

    title_found = False

    for ordered in ordered_pages:

        page_number = ordered.page_number

        lines = [
            line
            for line in ordered.lines
            if id(line) in retained_ids
        ]

        page_tables = [
            table
            for table in filtered.tables
            if table.page_number == page_number
        ]

        page_images = [
            image
            for image in images
            if image.page_number == page_number
        ]

        if not page_tables and not page_images:

            # Preserve the restored reading order,
            # including supported two-column pages.

            result.blocks.extend(
                build_text_blocks(lines)
            )

            continue

        events = []

        for index, line in enumerate(lines):

            bbox = line.line.bbox

            events.append((
                bbox.top,
                bbox.x0,
                0,
                index,
                line,
            ))

        for index, table in enumerate(
            page_tables
        ):

            events.append((
                table.bbox.top,
                table.bbox.x0,
                1,
                index,
                table,
            ))

        for index, image in enumerate(
            page_images
        ):

            events.append((
                image.bbox.top,
                image.bbox.x0,
                2,
                index,
                image,
            ))

        events.sort(
            key=lambda event: event[:4]
        )

        pending = []

        def flush_text():

            result.blocks.extend(
                build_text_blocks(pending)
            )

            pending.clear()

        for _, _, kind, _, item in events:

            if kind == 0:

                pending.append(item)

                continue

            flush_text()

            block_kind = (
                "table"
                if kind == 1
                else "image"
            )

            result.blocks.append(
                ArticleBlock(
                    page_number=page_number,
                    kind=block_kind,
                    bbox=item.bbox,
                    content=item,
                )
            )

        flush_text()

    for block in result.blocks:

        if (
            block.kind == "heading"
            and isinstance(
                block.content, ContentBlock
            )
            and block.content.heading_level == 1
        ):

            result.title = block.content.text

            title_found = True

            break

    if not title_found and not result.title:

        from pathlib import Path

        result.title = Path(
            document.filename
        ).stem

    return result
