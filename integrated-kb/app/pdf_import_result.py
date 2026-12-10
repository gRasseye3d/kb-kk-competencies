"""Validate intermediate PDF conversion results."""

import json
import os
import re
import stat

from dataclasses import dataclass
from pathlib import Path

from .pdf_links import extract_pdf_ids
from .pdf_import_repository import normalize_uuid
from .pdf_converter.image_optimizer import OptimizedAsset


MAX_RESULT_BYTES = 16 * 1024 * 1024
MAX_HTML_LENGTH = 500000
MAX_ASSETS = 500
MAX_ASSET_BYTES = 100 * 1024 * 1024

ASSET_NAME = re.compile(r"[0-9a-f]{64}\.png")
CHECKSUM = re.compile(r"[0-9a-f]{64}")


class PDFResultError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ValidatedImportResult:

    pdf_id: str
    filename: str
    title: str
    page_count: int
    html: str
    warnings: tuple
    assets: tuple
    scan_candidates: tuple


def require(condition, message):

    if not condition:
        raise PDFResultError(message)


def valid_integer(value, minimum, maximum):

    return (
        type(value) is int
        and minimum <= value <= maximum
    )


def validate_asset(asset):

    require(
        isinstance(asset, dict),
        "Invalid image metadata",
    )

    expected = {
        "filename",
        "width",
        "height",
        "byte_size",
        "checksum_sha256",
        "pixel_sha256",
        "media_type",
    }

    require(
        set(asset) == expected,
        "Invalid image fields",
    )

    require(
        isinstance(asset["filename"], str)
        and ASSET_NAME.fullmatch(asset["filename"]),
        "Invalid image filename",
    )

    for key in ("checksum_sha256", "pixel_sha256"):

        require(
            isinstance(asset[key], str)
            and CHECKSUM.fullmatch(asset[key]),
            "Invalid image checksum",
        )

    require(
        asset["filename"]
        == asset["pixel_sha256"] + ".png",
        "Image identity mismatch",
    )

    require(
        valid_integer(asset["width"], 1, 4096)
        and valid_integer(asset["height"], 1, 4096),
        "Invalid image dimensions",
    )

    require(
        asset["width"] * asset["height"] <= 12000000,
        "Image pixel limit exceeded",
    )

    require(
        valid_integer(
            asset["byte_size"], 1, MAX_ASSET_BYTES
        ),
        "Invalid image size",
    )

    require(
        asset["media_type"] == "image/png",
        "Invalid image media type",
    )

    return OptimizedAsset(**asset)


def validate_payload(payload, job):

    require(
        isinstance(payload, dict),
        "Invalid result object",
    )

    expected = {
        "version",
        "pdf_id",
        "filename",
        "title",
        "page_count",
        "html",
        "warnings",
        "assets",
        "scan_candidates",
    }

    require(
        set(payload) == expected,
        "Invalid result fields",
    )

    require(
        type(payload["version"]) is int
        and payload["version"] == 1,
        "Unsupported result version",
    )

    pdf_id = normalize_uuid(job["pdf_id"])

    require(
        payload["pdf_id"] == pdf_id,
        "PDF identifier mismatch",
    )

    require(
        isinstance(payload["filename"], str)
        and payload["filename"] == job["filename"],
        "Original filename mismatch",
    )

    title = payload["title"]
    html = payload["html"]
    page_count = payload["page_count"]

    require(
        isinstance(title, str)
        and 0 < len(title.strip()) <= 500
        and len(title) <= 500
        and "\x00" not in title,
        "Invalid article title",
    )

    require(
        isinstance(html, str)
        and 0 < len(html) <= MAX_HTML_LENGTH
        and "\x00" not in html,
        "Invalid article HTML",
    )

    require(
        valid_integer(page_count, 1, 300),
        "Invalid page count",
    )

    require(
        extract_pdf_ids(html) == {pdf_id},
        "Original PDF attachment mismatch",
    )

    warnings = payload["warnings"]

    require(
        isinstance(warnings, list)
        and len(warnings) <= 10000,
        "Invalid warnings",
    )

    require(
        all(
            isinstance(item, str)
            and len(item) <= 4000
            and "\x00" not in item
            for item in warnings
        ),
        "Invalid warning text",
    )

    raw_assets = payload["assets"]

    require(
        isinstance(raw_assets, list)
        and len(raw_assets) <= MAX_ASSETS,
        "Invalid image collection",
    )

    assets = tuple(
        validate_asset(item)
        for item in raw_assets
    )

    require(
        len({item.filename for item in assets})
        == len(assets),
        "Duplicate image assets",
    )

    require(
        sum(item.byte_size for item in assets)
        <= MAX_ASSET_BYTES,
        "Total image size exceeded",
    )

    candidates = payload["scan_candidates"]

    require(
        isinstance(candidates, list)
        and len(candidates) <= page_count,
        "Invalid scan candidates",
    )

    seen_pages = set()

    for candidate in candidates:

        require(
            isinstance(candidate, dict)
            and set(candidate) == {
                "page_number",
                "eligible",
                "reason",
            },
            "Invalid scan candidate fields",
        )

        number = candidate["page_number"]

        require(
            valid_integer(number, 1, page_count)
            and number not in seen_pages,
            "Invalid scan page number",
        )

        require(
            candidate["eligible"] is True
            and isinstance(candidate["reason"], str)
            and len(candidate["reason"]) <= 4000
            and "\x00" not in candidate["reason"],
            "Invalid scan candidate",
        )

        seen_pages.add(number)

    return ValidatedImportResult(
        pdf_id=pdf_id,
        filename=payload["filename"],
        title=title,
        page_count=page_count,
        html=html,
        warnings=tuple(warnings),
        assets=assets,
        scan_candidates=tuple(candidates),
    )


def unique_object(pairs):

    result = {}

    for key, value in pairs:

        require(
            key not in result,
            "Duplicate JSON key",
        )

        result[key] = value

    return result


def load_import_result(path, job):

    path = Path(path)

    descriptor = os.open(
        path,
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK,
    )

    with os.fdopen(descriptor, "rb") as source:

        info = os.fstat(source.fileno())

        require(
            stat.S_ISREG(info.st_mode)
            and 0 < info.st_size <= MAX_RESULT_BYTES,
            "Invalid result file",
        )

        data = source.read(MAX_RESULT_BYTES + 1)

        require(
            len(data) == info.st_size,
            "Result file size mismatch",
        )

    try:

        payload = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=unique_object,
        )

    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise PDFResultError(
            "Invalid result JSON"
        ) from None

    return validate_payload(payload, job)
