"""Orchestrate the complete OCR processing pipeline."""

from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from .models import PDFDocument

from .ocr_visual_analysis import (
    OCRVisualAnalysis,
    analyze_scan_page,
)

from .exceptions import PDFConversionError

from .page_classifier import (
    PageClassification,
    classify_document,
)

from .ocr_renderer import (
    render_ocr_pages,
)

from .ocr_preprocessor import (
    preprocess_ocr_pages,
)

from .ocr_recognizer import (
    recognize_ocr_pages,
    OCRRecognitionError,
)

from .ocr_structure import (
    reconstruct_ocr_document,
)

from .ocr_adapter import (
    AdaptedOCRDocument,
    adapt_ocr_document,
)


@dataclass(frozen=True, slots=True)
class OCRPageQuality:

    page_number: int
    word_count: int
    mean_confidence: float
    min_confidence: float
    low_confidence_words: int

    @property
    def low_confidence_ratio(self) -> float:
        if not self.word_count:
            return 0.0
        return self.low_confidence_words / self.word_count


@dataclass(slots=True)
class OCRPipelineResult:

    filename: str

    adapted: AdaptedOCRDocument

    classifications: list[
        PageClassification
    ] = field(default_factory=list)

    requested_pages: list[int] = field(
        default_factory=list
    )

    processed_pages: list[int] = field(
        default_factory=list
    )

    failed_pages: list[int] = field(
        default_factory=list
    )

    attempted: bool = False
    completed: bool = False

    page_quality: list[OCRPageQuality] = field(
        default_factory=list
    )

    visual_analysis: list[OCRVisualAnalysis] = field(
        default_factory=list
    )

    warnings: list[str] = field(
        default_factory=list
    )


def run_ocr_pipeline(
    source: str | Path,
    document: PDFDocument,
    workspace: str | Path,
) -> OCRPipelineResult:

    path = Path(source)
    workspace = Path(workspace)

    if path.name != document.filename:

        raise ValueError(
            "OCR source filename mismatch"
        )

    if not path.is_file():

        raise FileNotFoundError(path)

    classifications = classify_document(
        document
    )

    requested = [
        item.page_number
        for item in classifications
        if item.requires_ocr
    ]

    result = OCRPipelineResult(
        filename=document.filename,
        adapted=AdaptedOCRDocument(
            filename=document.filename,
        ),
        classifications=classifications,
        requested_pages=requested,
    )

    if not requested:

        result.completed = True

        return result

    result.attempted = True

    workspace.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    stage = "rendering"

    try:

        with TemporaryDirectory(
            prefix="ocr-pipeline-",
            dir=workspace,
        ) as temporary:

            temporary = Path(temporary)

            rendered_dir = (
                temporary / "rendered"
            )

            prepared_dir = (
                temporary / "prepared"
            )

            rendering = render_ocr_pages(
                path,
                rendered_dir,
            )

            rendered_numbers = [
                page.page_number
                for page in rendering.pages
            ]

            if rendered_numbers != requested:

                raise ValueError(
                    "OCR rendered page mismatch"
                )

            result.warnings.extend(
                rendering.warnings
            )

            stage = "preprocessing"

            preprocessing = preprocess_ocr_pages(
                rendering,
                rendered_dir,
                prepared_dir,
            )

            result.warnings.extend(
                preprocessing.warnings
            )

            stage = "recognition"

            recognition = recognize_ocr_pages(
                preprocessing,
                prepared_dir,
            )

            result.warnings.extend(
                recognition.warnings
            )

            stage = "structure"

            structure = reconstruct_ocr_document(
                recognition
            )

            stage = "adaptation"

            adapted = adapt_ocr_document(
                structure
            )

            numbers = [
                page.page_number
                for page in adapted.pages
            ]

            if (
                len(numbers) != len(set(numbers))
                or set(numbers) != set(requested)
            ):

                raise ValueError(
                    "OCR adapted page mismatch"
                )

            quality = [
                OCRPageQuality(
                    page_number=page.page_number,
                    word_count=len(page.words),
                    mean_confidence=page.mean_confidence,
                    min_confidence=min(
                        (word.confidence for word in page.words),
                        default=0.0,
                    ),
                    low_confidence_words=page.low_confidence_words,
                )
                for page in recognition.pages
            ]

            if (
                len(quality) != len(requested)
                or {item.page_number for item in quality}
                != set(requested)
            ):
                raise ValueError(
                    "OCR quality page mismatch"
                )

            rendered_by_page = {
                page.page_number: page
                for page in rendering.pages
            }

            visual_analysis = []

            for page in recognition.pages:

                rendered = rendered_by_page.get(
                    page.page_number
                )

                if rendered is None:
                    result.warnings.append(
                        f"Страница {page.page_number}: "
                        "изображение для анализа отсутствует."
                    )
                    continue

                try:
                    analysis = analyze_scan_page(
                        rendered_dir / rendered.filename,
                        page,
                    )

                except (OSError, ValueError) as error:
                    result.warnings.append(
                        f"Страница {page.page_number}: "
                        "визуальный анализ недоступен "
                        f"({type(error).__name__}). "
                        "Необходимо сохранить скан."
                    )
                    continue

                visual_analysis.append(analysis)

            result.visual_analysis = visual_analysis
            result.page_quality = quality
            result.adapted = adapted

            result.processed_pages = [
                page.page_number
                for page in adapted.pages
                if page.word_count > 0
            ]

            result.failed_pages = sorted(
                set(requested)
                - set(result.processed_pages)
            )

            result.warnings.extend(
                adapted.warnings
            )

            for number in result.failed_pages:

                result.warnings.append(
                    f"Страница {number}: "
                    "OCR не распознал текст."
                )

            result.completed = (
                not result.failed_pages
            )

    except (
        PDFConversionError,
        OCRRecognitionError,
    ) as error:

        result.adapted = AdaptedOCRDocument(
            filename=document.filename,
        )

        result.visual_analysis = []
        result.page_quality = []
        result.processed_pages = []

        result.failed_pages = list(
            requested
        )

        result.completed = False

        result.warnings.append(
            f"Ошибка OCR на этапе {stage}: "
            f"{type(error).__name__}. "
            "Требуется сохранение "
            "исходного содержимого."
        )

    result.warnings = list(
        dict.fromkeys(result.warnings)
    )

    return result
