"""Full PDF conversion with optional automatic OCR."""

from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from .extractor import extract_document
from .tables import extract_document_tables

from .images import extract_document_images

from .image_optimizer import (
    ImageOptimizationResult,
    optimize_document_images,
)

from .article_builder import (
    ArticleStructure,
    build_article_structure,
)

from .article_html import render_article

from .ocr_scan_policy import (
    ScanExclusionDecision,
    assess_scan_exclusion,
)

from .ocr_pipeline import (
    OCRPipelineResult,
    run_ocr_pipeline,
)

from .ocr_deduplication import (
    remove_native_duplicates,
)

from .ocr_integration import (
    integrate_ocr_article,
)


@dataclass(slots=True)
class FullConversionResult:

    filename: str
    title: str
    page_count: int
    html: str
    article: ArticleStructure
    image_assets: ImageOptimizationResult
    warnings: list[str]

    ocr: OCRPipelineResult | None = None

    ocr_removed_duplicate_blocks: int = 0
    ocr_removed_duplicate_lines: int = 0

    scan_exclusion_decisions: list[ScanExclusionDecision] = field(
        default_factory=list
    )


def convert_full_article(
    source: str | Path,
    output_dir: str | Path,
    *,
    enable_ocr: bool = True,
) -> FullConversionResult:

    path = Path(source)
    destination = Path(output_dir)

    document = extract_document(path)

    detection = extract_document_tables(
        path
    )

    destination.mkdir(
        parents=True,
        exist_ok=False,
        mode=0o700,
    )

    ocr = None

    with TemporaryDirectory(
        prefix="pdf-conversion-",
        dir=destination,
    ) as temporary:

        temporary = Path(temporary)

        raw_images = (
            temporary / "raw-images"
        )

        extraction = extract_document_images(
            path,
            raw_images,
        )

        optimization = optimize_document_images(
            extraction,
            raw_images,
            destination / "images",
        )

        if enable_ocr:

            ocr = run_ocr_pipeline(
                path,
                document,
                temporary,
            )

    article = build_article_structure(
        document,
        detection.tables,
        optimization.placements,
    )

    removed_blocks = 0
    removed_lines = 0
    scan_exclusion_decisions = []

    warnings = (
        list(detection.warnings)
        + list(extraction.warnings)
        + list(optimization.warnings)
    )

    if ocr is not None:

        warnings.extend(
            ocr.warnings
        )

        if ocr.requested_pages:

            cleaned = remove_native_duplicates(
                article,
                ocr.adapted,
            )

            integrated = integrate_ocr_article(
                cleaned.article,
                ocr.adapted,
                ocr.classifications,
            )

            article = integrated.article

            quality_by_page = {
                item.page_number: item
                for item in ocr.page_quality
            }

            visual_by_page = {
                item.page_number: item
                for item in ocr.visual_analysis
            }

            for classification in ocr.classifications:

                number = classification.page_number

                if not classification.requires_ocr:
                    continue

                decision = assess_scan_exclusion(
                    classification,
                    quality_by_page.get(number),
                    visual_by_page.get(number),
                    integrated=(
                        number in integrated.integrated_pages
                        and number in ocr.processed_pages
                        and number not in ocr.failed_pages
                    ),
                )

                scan_exclusion_decisions.append(decision)

            removed_blocks = (
                cleaned.removed_block_count
            )

            removed_lines = (
                cleaned.removed_line_count
            )

            warnings.extend(
                cleaned.warnings
            )

            warnings.extend(
                integrated.warnings
            )

            for number in integrated.fallback_pages:

                has_image = any(
                    block.page_number == number
                    and block.kind == "image"
                    for block in article.blocks
                )

                if not has_image:

                    warnings.append(
                        f"Страница {number}: "
                        "резервное изображение "
                        "отсутствует. "
                        "Проверьте оригинальный PDF."
                    )

            if integrated.integrated_pages:

                warnings.append(
                    "Распознанный текст OCR "
                    "требует проверки. "
                    "Исходные изображения "
                    "сохранены."
                )

        for classification in ocr.classifications:

            if classification.page_type.value == "UNKNOWN":

                warnings.append(
                    f"Страница "
                    f"{classification.page_number}: "
                    "тип содержимого не определён. "
                    "Проверьте оригинальный PDF."
                )

    else:

        warnings.append(
            "OCR отключён. "
            "Текст сканированных страниц "
            "может отсутствовать."
        )

    html = render_article(
        article
    )

    warnings = list(
        dict.fromkeys(
            article.warnings + warnings
        )
    )

    return FullConversionResult(
        filename=document.filename,
        title=article.title,
        page_count=document.page_count,
        html=html,
        article=article,
        image_assets=optimization,
        warnings=warnings,
        ocr=ocr,
        ocr_removed_duplicate_blocks=removed_blocks,
        ocr_removed_duplicate_lines=removed_lines,
        scan_exclusion_decisions=scan_exclusion_decisions,
    )
