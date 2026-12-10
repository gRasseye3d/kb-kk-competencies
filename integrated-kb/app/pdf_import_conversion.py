"""Isolated PDF conversion entry point."""

import json
import sys

from dataclasses import asdict
from pathlib import Path

from .pdf_converter.full_service import (
    convert_full_article,
)

from .pdf_converter.article_attachment import (
    compose_article_with_attachment,
)

from .pdf_converter.exceptions import (
    PDFValidationError,
    PDFLimitError,
    PDFConversionError,
)


MAX_HTML_LENGTH = 500000
MAX_RESULT_BYTES = 16 * 1024 * 1024


class ImportConversionError(Exception):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def convert_import(source, output_dir, pdf_id, filename):
    """Convert a verified PDF into an article payload."""

    source = Path(source)
    output_dir = Path(output_dir)

    try:
        result = convert_full_article(
            source,
            output_dir,
            enable_ocr=True,
        )

    except PDFValidationError:
        raise ImportConversionError(
            "invalid_pdf"
        ) from None

    except PDFLimitError:
        raise ImportConversionError(
            "conversion_limit"
        ) from None

    except PDFConversionError:
        raise ImportConversionError(
            "conversion_failed"
        ) from None

    article = compose_article_with_attachment(
        result,
        pdf_id,
    )

    if len(article.html) > MAX_HTML_LENGTH:
        raise ImportConversionError(
            "preview_too_large"
        )

    title = article.title.strip()

    if not title or title == source.stem:
        title = Path(filename).stem

    title = title.strip()[:500] or "PDF"

    payload = {
        "version": 1,
        "pdf_id": article.pdf_id,
        "filename": filename,
        "title": title,
        "page_count": article.page_count,
        "html": article.html,
        "warnings": list(article.warnings),
        "assets": [
            asdict(asset)
            for asset in result.image_assets.assets
        ],
        "scan_candidates": [
            asdict(decision)
            for decision in result.scan_exclusion_decisions
            if decision.eligible
        ],
    }

    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    if len(encoded) > MAX_RESULT_BYTES:
        raise ImportConversionError(
            "conversion_limit"
        )

    destination = output_dir / "result.json"

    with destination.open("xb") as output:
        output.write(encoded)

    return destination


def main():

    if len(sys.argv) != 5:
        return 2

    source, output_dir, pdf_id, filename = sys.argv[1:]

    try:
        convert_import(
            source,
            output_dir,
            pdf_id,
            filename,
        )

    except ImportConversionError as error:
        print(error.code, file=sys.stderr)
        return 1

    except Exception:
        print("internal_error", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
