"""Extract structured content from PDF documents."""

from pathlib import Path

import pdfplumber

from .exceptions import (
    PDFConversionError,
    PDFValidationError,
    PDFLimitError,
    PDFExtractionError,
)

from .models import (
    BoundingBox,
    TextSpan,
    ImageRegion,
    PageContent,
    PDFDocument,
)


MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_PAGES = 300
MAX_TOTAL_SPANS = 250_000
MAX_TOTAL_IMAGES = 5_000


def validate_pdf(path: Path) -> None:
    """Validate a local PDF before extraction."""

    if not path.is_file():
        raise PDFValidationError("PDF file not found")

    size = path.stat().st_size

    if size <= 0:
        raise PDFValidationError("PDF file is empty")

    if size > MAX_FILE_SIZE:
        raise PDFLimitError("PDF exceeds 50 MiB limit")

    with path.open("rb") as stream:
        header = stream.read(1024)

    if b"%PDF-" not in header:
        raise PDFValidationError("Invalid PDF header")


def make_bbox(item: dict) -> BoundingBox:
    """Convert pdfplumber coordinates into a bounding box."""

    return BoundingBox(
        x0=float(item.get("x0", 0)),
        top=float(item.get("top", 0)),
        x1=float(item.get("x1", 0)),
        bottom=float(item.get("bottom", 0)),
    )


def extract_spans(page, remaining: int) -> list[TextSpan]:
    """Extract words with position and font information."""

    words = page.extract_words(
        x_tolerance=2,
        y_tolerance=3,
        keep_blank_chars=False,
        use_text_flow=False,
        extra_attrs=["fontname", "size"],
    )

    if len(words) > remaining:
        raise PDFLimitError("Document contains too many text spans")

    spans = []

    for word in words:
        font_name = str(word.get("fontname") or "")
        from .font_styles import detect_font_style
        style = detect_font_style(font_name)

        spans.append(
            TextSpan(
                text=str(word.get("text") or ""),
                bbox=make_bbox(word),
                font_name=font_name,
                font_size=float(word.get("size") or 0),
                bold=style.bold,
                italic=style.italic,
            )
        )

    from .hyperlinks import (
        extract_hyperlink_regions,
        assign_span_hyperlinks,
    )

    regions = extract_hyperlink_regions(page)
    if regions:
        assign_span_hyperlinks(spans, regions)

    return spans


def extract_images(page, remaining: int) -> list[ImageRegion]:
    """Extract image positions without decoding image data."""

    if len(page.images) > remaining:
        raise PDFLimitError("Document contains too many images")

    return [
        ImageRegion(
            bbox=make_bbox(image),
            width=float(image.get("width", 0)),
            height=float(image.get("height", 0)),
        )
        for image in page.images
    ]


def extract_document(source: str | Path) -> PDFDocument:
    """Extract structured content from a local PDF file."""

    path = Path(source)

    try:
        validate_pdf(path)

        with pdfplumber.open(path) as pdf:
            page_count = len(pdf.pages)

            if page_count == 0:
                raise PDFValidationError("PDF contains no pages")

            if page_count > MAX_PAGES:
                raise PDFLimitError(
                    f"PDF exceeds {MAX_PAGES} page limit"
                )

            metadata = pdf.metadata or {}

            document = PDFDocument(
                filename=path.name,
                page_count=page_count,
                title=str(metadata.get("Title") or ""),
                author=str(metadata.get("Author") or ""),
            )

            remaining_spans = MAX_TOTAL_SPANS
            remaining_images = MAX_TOTAL_IMAGES

            for number, page in enumerate(pdf.pages, start=1):
                try:
                    text = page.extract_text() or ""
                    spans = extract_spans(page, remaining_spans)
                    images = extract_images(page, remaining_images)

                    remaining_spans -= len(spans)
                    remaining_images -= len(images)

                    requires_ocr = (
                        len(text.strip()) < 30 and bool(images)
                    )

                    document.pages.append(
                        PageContent(
                            number=number,
                            width=float(page.width),
                            height=float(page.height),
                            text=text,
                            spans=spans,
                            images=images,
                            requires_ocr=requires_ocr,
                        )
                    )

                    if requires_ocr:
                        document.warnings.append(
                            f"Page {number}: possible scanned content"
                        )
                finally:
                    page.close()

            return document

    except PDFConversionError:
        raise

    except Exception as exc:
        raise PDFExtractionError(
            f"Unable to extract PDF: {type(exc).__name__}"
        ) from exc
