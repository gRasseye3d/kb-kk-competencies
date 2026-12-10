"""Conservative visual analysis of recognized scan pages."""

import math

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from .ocr_recognizer import RecognizedOCRPage


MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_SIDE = 5000

FOREGROUND_THRESHOLD = 210
TEXT_PADDING_RATIO = 0.08


@dataclass(frozen=True, slots=True)
class OCRVisualAnalysis:

    page_number: int
    word_count: int
    total_pixels: int
    foreground_pixels: int
    residual_pixels: int

    @property
    def residual_foreground_ratio(self) -> float:
        if not self.foreground_pixels:
            return 0.0

        return (
            self.residual_pixels
            / self.foreground_pixels
        )

    @property
    def residual_page_ratio(self) -> float:
        if not self.total_pixels:
            return 0.0

        return (
            self.residual_pixels
            / self.total_pixels
        )


def analyze_scan_page(
    source: str | Path,
    recognized: RecognizedOCRPage,
) -> OCRVisualAnalysis:

    with Image.open(source) as original:

        width, height = original.size

        if (
            width <= 0
            or height <= 0
            or width > MAX_IMAGE_SIDE
            or height > MAX_IMAGE_SIDE
            or width * height > MAX_IMAGE_PIXELS
        ):
            raise ValueError(
                "Invalid visual analysis dimensions"
            )

        if original.format != "PNG":
            raise ValueError(
                "Expected rendered PNG page"
            )

        if original.size != (
            recognized.width,
            recognized.height,
        ):
            raise ValueError(
                "OCR visual geometry mismatch"
            )

        with original.convert("L") as gray:

            with Image.new("L", gray.size, 0) as mask:

                draw = ImageDraw.Draw(mask)

                for word in recognized.words:

                    if word.page_number != recognized.page_number:
                        raise ValueError(
                            "Foreign OCR word"
                        )

                    box = word.pixel_bbox

                    coordinates = (
                        box.x0,
                        box.top,
                        box.x1,
                        box.bottom,
                    )

                    if not all(
                        math.isfinite(value)
                        for value in coordinates
                    ):
                        raise ValueError(
                            "Invalid OCR coordinates"
                        )

                    if not (
                        0 <= box.x0 < box.x1 <= width
                        and 0 <= box.top < box.bottom <= height
                    ):
                        raise ValueError(
                            "OCR word outside image"
                        )

                    padding = max(
                        2,
                        math.ceil(
                            (box.bottom - box.top)
                            * TEXT_PADDING_RATIO
                        ),
                    )

                    draw.rectangle(
                        (
                            max(
                                0,
                                math.floor(box.x0) - padding,
                            ),
                            max(
                                0,
                                math.floor(box.top) - padding,
                            ),
                            min(
                                width - 1,
                                math.ceil(box.x1) + padding,
                            ),
                            min(
                                height - 1,
                                math.ceil(box.bottom) + padding,
                            ),
                        ),
                        fill=255,
                    )

                with gray.point(
                    lambda value: (
                        255
                        if value < FOREGROUND_THRESHOLD
                        else 0
                    )
                ) as foreground:

                    foreground_pixels = (
                        foreground.histogram()[255]
                    )

                    with foreground.copy() as residual:

                        residual.paste(0, mask=mask)

                        residual_pixels = (
                            residual.histogram()[255]
                        )

    return OCRVisualAnalysis(
        page_number=recognized.page_number,
        word_count=len(recognized.words),
        total_pixels=width * height,
        foreground_pixels=foreground_pixels,
        residual_pixels=residual_pixels,
    )
