"""Compose converted article with its original PDF reference."""

from dataclasses import dataclass
from uuid import UUID

from ..pdf_links import extract_pdf_ids
from .full_service import FullConversionResult


@dataclass(frozen=True, slots=True)
class ArticleWithAttachment:

    title: str
    html: str
    pdf_id: str
    filename: str
    page_count: int
    warnings: tuple[str, ...]


def normalize_pdf_id(pdf_id: str) -> str:

    if not isinstance(pdf_id, str):
        raise ValueError("Invalid PDF identifier")

    try:
        normalized = str(UUID(pdf_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid PDF identifier") from None

    if pdf_id.lower() != normalized:
        raise ValueError("Invalid PDF identifier")

    return normalized


def render_pdf_attachment(pdf_id: str) -> str:

    normalized = normalize_pdf_id(pdf_id)

    return f'<div data-pdf-id="{normalized}"></div>'


def compose_article_with_attachment(
    result: FullConversionResult,
    pdf_id: str,
) -> ArticleWithAttachment:

    normalized = normalize_pdf_id(pdf_id)

    if extract_pdf_ids(result.html):
        raise ValueError(
            "Converted article already contains PDF references"
        )

    marker = render_pdf_attachment(normalized)

    html = "\n".join(
        part for part in (
            result.html.rstrip(),
            marker,
        )
        if part
    )

    if extract_pdf_ids(html) != {normalized}:
        raise ValueError("PDF attachment validation failed")

    return ArticleWithAttachment(
        title=result.title,
        html=html,
        pdf_id=normalized,
        filename=result.filename,
        page_count=result.page_count,
        warnings=tuple(result.warnings),
    )
