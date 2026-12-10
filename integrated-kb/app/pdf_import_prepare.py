"""Prepare validated PDF articles for database persistence."""

from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .content import clean
from .pdf_links import extract_pdf_ids

from .pdf_image_storage import (
    PDF_IMAGE_DIR,
    STORAGE_NAME,
    store_pdf_images,
)

from .pdf_image_links import map_image_urls


MAX_HTML_LENGTH = 500000


class ArticlePreparationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PreparedImportArticle:

    pdf_id: str
    title: str
    page_count: int
    html: str
    warnings: tuple
    images: tuple
    scan_candidates: tuple


class ArticleImageParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sources = Counter()

    def handle_starttag(self, tag, attrs):

        if tag != "img":
            return

        sources = [
            value
            for name, value in attrs
            if name == "src"
        ]

        if len(sources) != 1 or not sources[0]:
            raise ArticlePreparationError(
                "Invalid article image reference"
            )

        self.sources[sources[0]] += 1


def extract_image_sources(html):

    parser = ArticleImageParser()
    parser.feed(html)
    parser.close()

    return parser.sources


def remove_prepared_images(
    images,
    storage_dir=PDF_IMAGE_DIR,
):

    directory = Path(storage_dir)

    if directory.is_symlink() or not directory.is_dir():
        raise ArticlePreparationError(
            "Invalid image storage directory"
        )

    images = tuple(images)

    for image in images:

        if not STORAGE_NAME.fullmatch(
            image.storage_name
        ):
            raise ArticlePreparationError(
                "Invalid stored image filename"
            )

    for image in images:

        (directory / image.storage_name).unlink(
            missing_ok=True
        )


def prepare_import_article(
    result,
    source_dir,
    *,
    storage_dir=PDF_IMAGE_DIR,
):

    original_sources = extract_image_sources(
        result.html
    )

    expected_sources = {
        "images/" + asset.filename
        for asset in result.assets
    }

    if set(original_sources) != expected_sources:
        raise ArticlePreparationError(
            "Article image assets mismatch"
        )

    if extract_pdf_ids(result.html) != {result.pdf_id}:
        raise ArticlePreparationError(
            "Original PDF attachment mismatch"
        )

    stored = store_pdf_images(
        result.assets,
        source_dir,
        storage_dir=storage_dir,
    )

    try:

        mapped_html = map_image_urls(
            result.html,
            stored,
        )

        expected_mapped_sources = Counter({
            image.url: original_sources[
                "images/" + image.source_filename
            ]
            for image in stored
        })

        if (
            extract_image_sources(mapped_html)
            != expected_mapped_sources
        ):
            raise ArticlePreparationError(
                "Image URL mapping mismatch"
            )

        safe_html = clean(mapped_html)

        if not 0 < len(safe_html) <= MAX_HTML_LENGTH:
            raise ArticlePreparationError(
                "Invalid prepared HTML length"
            )

        if extract_pdf_ids(safe_html) != {result.pdf_id}:
            raise ArticlePreparationError(
                "Original PDF attachment lost"
            )

        if (
            extract_image_sources(safe_html)
            != expected_mapped_sources
        ):
            raise ArticlePreparationError(
                "Image references lost during sanitization"
            )

        if clean(safe_html) != safe_html:
            raise ArticlePreparationError(
                "HTML sanitization is not idempotent"
            )

        return PreparedImportArticle(
            pdf_id=result.pdf_id,
            title=result.title,
            page_count=result.page_count,
            html=safe_html,
            warnings=result.warnings,
            images=tuple(stored),
            scan_candidates=result.scan_candidates,
        )

    except BaseException:

        remove_prepared_images(
            stored,
            storage_dir=storage_dir,
        )

        raise
