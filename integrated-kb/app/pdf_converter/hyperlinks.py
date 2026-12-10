"""Safe extraction and geometric matching of PDF links."""

import math
import re

from dataclasses import dataclass
from urllib.parse import urlsplit

from .models import BoundingBox, TextSpan


MAX_URI_LENGTH = 4096
MAX_PAGE_LINKS = 1000
MIN_SPAN_COVERAGE = 0.90

UNSAFE_CHARACTERS = re.compile(
    r"[\x00-\x20\x7f-\x9f\\]"
)

INVALID_PERCENT = re.compile(
    r"%(?![0-9a-fA-F]{2})"
)

ENCODED_CONTROL = re.compile(
    r"%(?:0[0-9a-f]|1[0-9a-f]|7f)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class HyperlinkRegion:
    href: str
    bbox: BoundingBox


def validate_href(value) -> str | None:
    """Accept only explicit HTTP, HTTPS and mailto URIs."""

    if not isinstance(value, str):
        return None

    if not value or len(value) > MAX_URI_LENGTH:
        return None

    if (
        UNSAFE_CHARACTERS.search(value)
        or INVALID_PERCENT.search(value)
        or ENCODED_CONTROL.search(value)
        or any(char.isspace() for char in value)
    ):
        return None

    try:
        parsed = urlsplit(value)

        if parsed.scheme.lower() in ("http", "https"):

            if not parsed.netloc or not parsed.hostname:
                return None

            if (
                parsed.username is not None
                or parsed.password is not None
            ):
                return None

            # Accessing port validates its syntax and range.
            parsed.port

            if "%" in parsed.hostname:
                return None

            return value

        if parsed.scheme.lower() == "mailto":

            if parsed.netloc or parsed.fragment:
                return None

            address = parsed.path

            if (
                address.count("@") != 1
                or address.startswith("@")
                or address.endswith("@")
                or any(
                    char in address
                    for char in '<>,;/"'
                )
            ):
                return None

            return value

    except (ValueError, UnicodeError):
        return None

    return None


def valid_bbox(box: BoundingBox) -> bool:

    values = (
        box.x0, box.top,
        box.x1, box.bottom,
    )

    return (
        all(math.isfinite(value) for value in values)
        and box.x1 > box.x0
        and box.bottom > box.top
    )


def extract_hyperlink_regions(page) -> list[HyperlinkRegion]:
    """Read safe URI annotations from a pdfplumber page."""

    annotations = page.hyperlinks or []

    # Preserve text rather than process excessive annotations.
    if len(annotations) > MAX_PAGE_LINKS:
        return []

    regions = []

    for annotation in annotations:

        data = annotation.get("data") or {}

        if not isinstance(data, dict):
            continue

        action = data.get("A")

        if not isinstance(action, dict):
            continue

        subtype = data.get("Subtype")
        action_type = action.get("S")

        if getattr(subtype, "name", None) != "Link":
            continue

        if getattr(action_type, "name", None) != "URI":
            continue

        href = validate_href(annotation.get("uri"))

        if href is None:
            continue

        try:
            box = BoundingBox(
                x0=float(annotation["x0"]),
                top=float(annotation["top"]),
                x1=float(annotation["x1"]),
                bottom=float(annotation["bottom"]),
            )

        except (KeyError, TypeError, ValueError, OverflowError):
            continue

        if not valid_bbox(box):
            continue

        regions.append(
            HyperlinkRegion(
                href=href,
                bbox=box,
            )
        )

    return regions


def span_coverage(
    span: BoundingBox,
    region: BoundingBox,
) -> float:
    """Calculate the fraction of a span covered by a link."""

    if not valid_bbox(span) or not valid_bbox(region):
        return 0.0

    width = max(
        0.0,
        min(span.x1, region.x1)
        - max(span.x0, region.x0),
    )

    height = max(
        0.0,
        min(span.bottom, region.bottom)
        - max(span.top, region.top),
    )

    area = (
        (span.x1 - span.x0)
        * (span.bottom - span.top)
    )

    if not math.isfinite(area) or area <= 0:
        return 0.0

    return min(1.0, width * height / area)


def assign_span_hyperlinks(
    spans: list[TextSpan],
    regions: list[HyperlinkRegion],
) -> int:
    """Assign links only to unambiguous, covered spans."""

    assigned = 0

    for span in spans:

        span.href = None

        if not span.text.strip():
            continue

        candidates = set()
        conflicts = set()

        for region in regions:

            coverage = span_coverage(
                span.bbox,
                region.bbox,
            )

            if coverage > 0:
                conflicts.add(region.href)

            if coverage >= MIN_SPAN_COVERAGE:
                candidates.add(region.href)

        if len(candidates) != 1:
            continue

        if len(conflicts) != 1:
            continue

        href = validate_href(next(iter(candidates)))

        if href is None:
            continue

        span.href = href
        assigned += 1

    return assigned
