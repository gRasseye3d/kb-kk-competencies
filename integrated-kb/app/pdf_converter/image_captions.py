"""Conservative detection of explicit image captions."""

import math
import re

from collections import Counter
from dataclasses import dataclass

from .article_builder import ArticleBlock
from .models import BoundingBox, ContentBlock
from .image_optimizer import ImagePlacement


MAX_CAPTION_GAP = 24.0
MIN_IMAGE_SIDE = 40.0
MIN_HORIZONTAL_OVERLAP = 0.60
MAX_CAPTION_LENGTH = 300

CAPTION_PATTERN = re.compile(
    r"^\s*(?:рисунок|рис\.|figure|fig\.)"
    r"\s+[1-9]\d{0,3}"
    r"(?:\.\d{1,3})*"
    r"(?:\s*[—–:\-.)]\s*\S.*)?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CaptionAssociation:
    image_index: int
    caption_index: int
    position: str
    gap: float


def valid_bbox(box: BoundingBox) -> bool:
    return (
        all(math.isfinite(value) for value in (
            box.x0, box.top, box.x1, box.bottom
        ))
        and box.x1 > box.x0
        and box.bottom > box.top
    )


def is_explicit_caption(text: str) -> bool:
    text = text.strip()

    return (
        0 < len(text) <= MAX_CAPTION_LENGTH
        and bool(CAPTION_PATTERN.fullmatch(text))
    )


def horizontal_overlap(
    first: BoundingBox,
    second: BoundingBox,
) -> float:

    overlap = max(
        0.0,
        min(first.x1, second.x1)
        - max(first.x0, second.x0),
    )

    width = min(
        first.x1 - first.x0,
        second.x1 - second.x0,
    )

    return overlap / width if width > 0 else 0.0


def detect_image_captions(
    blocks: list[ArticleBlock],
) -> list[CaptionAssociation]:

    candidates = []

    for index, image in enumerate(blocks):

        if (
            image.kind != "image"
            or not isinstance(
                image.content, ImagePlacement
            )
            or not valid_bbox(image.bbox)
        ):
            continue

        if (
            image.bbox.x1 - image.bbox.x0
            < MIN_IMAGE_SIDE
            or image.bbox.bottom - image.bbox.top
            < MIN_IMAGE_SIDE
        ):
            continue

        for neighbor_index in (
            index - 1, index + 1
        ):

            if not 0 <= neighbor_index < len(blocks):
                continue

            caption = blocks[neighbor_index]

            if (
                caption.page_number != image.page_number
                or caption.kind not in (
                    "paragraph", "heading"
                )
                or not isinstance(
                    caption.content, ContentBlock
                )
                or not valid_bbox(caption.bbox)
                or not is_explicit_caption(
                    caption.content.text
                )
            ):
                continue

            if neighbor_index < index:
                position = "above"
                gap = (
                    image.bbox.top
                    - caption.bbox.bottom
                )
            else:
                position = "below"
                gap = (
                    caption.bbox.top
                    - image.bbox.bottom
                )

            if not 0 <= gap <= MAX_CAPTION_GAP:
                continue

            if horizontal_overlap(
                image.bbox, caption.bbox
            ) < MIN_HORIZONTAL_OVERLAP:
                continue

            candidates.append(
                CaptionAssociation(
                    image_index=index,
                    caption_index=neighbor_index,
                    position=position,
                    gap=gap,
                )
            )

    image_counts = Counter(
        item.image_index for item in candidates
    )

    caption_counts = Counter(
        item.caption_index for item in candidates
    )

    return [
        item for item in candidates
        if image_counts[item.image_index] == 1
        and caption_counts[item.caption_index] == 1
    ]
