"""Process individual PDF article import jobs."""

import logging
import tempfile

from pathlib import Path
from time import monotonic

from . import pdf_import_repository as repository

from .pdf_import_source import (
    PDF_STORAGE_DIR,
    PDFSourceError,
    prepare_pdf_source,
)

from .pdf_import_process import (
    PDFProcessError,
    run_import_conversion,
)

from .pdf_import_result import load_import_result

from .pdf_import_prepare import (
    prepare_import_article,
)

from .pdf_import_cleanup import (
    cleanup_unregistered_images,
)

from .pdf_image_storage import PDF_IMAGE_DIR


logger = logging.getLogger(__name__)


def process_import(
    job,
    *,
    pdf_storage_dir=PDF_STORAGE_DIR,
    image_storage_dir=PDF_IMAGE_DIR,
    timeout=repository.MAX_PROCESSING_SECONDS,
):

    import_id = repository.normalize_uuid(job["id"])
    worker_token = repository.normalize_uuid(
        job["worker_token"]
    )

    prepared = None
    error_code = "internal_error"
    deadline = monotonic() + timeout

    def lease_check():

        return repository.has_valid_lease(
            import_id,
            worker_token,
        )

    def check_active():

        if monotonic() >= deadline:
            raise PDFProcessError(
                "processing_timeout"
            )

        if not lease_check():
            raise PDFProcessError("lease_lost")

    try:

        check_active()

        with tempfile.TemporaryDirectory(
            prefix="kb-pdf-import-"
        ) as temporary:

            workspace = Path(temporary)

            source = prepare_pdf_source(
                job,
                workspace,
                storage_dir=pdf_storage_dir,
            )

            check_active()

            output_dir = workspace / "converted"

            result_path = run_import_conversion(
                source,
                output_dir,
                job["pdf_id"],
                job["filename"],
                timeout=deadline - monotonic(),
                lease_check=lease_check,
            )

            check_active()

            result = load_import_result(
                result_path,
                job,
            )

            check_active()

            prepared = prepare_import_article(
                result,
                output_dir / "images",
                storage_dir=image_storage_dir,
            )

            check_active()

        repository.complete_import(
            import_id,
            worker_token,
            prepared,
        )

        return "ready"

    except PDFSourceError as error:

        error_code = error.code

    except PDFProcessError as error:

        error_code = error.code

    except repository.ImportLeaseLostError:

        error_code = "lease_lost"

    except Exception:

        logger.warning(
            "PDF import processing failed"
        )

    if error_code == "lease_lost":

        outcome = "lease_lost"

    else:

        if error_code not in repository.WORKER_ERROR_CODES:
            error_code = "internal_error"

        try:

            changed = repository.fail_import(
                import_id,
                worker_token,
                error_code,
            )

            outcome = (
                "failed" if changed else "deferred"
            )

        except Exception:

            logger.warning(
                "PDF import failure status deferred"
            )

            outcome = "deferred"

    if prepared is not None:

        try:

            cleanup_unregistered_images(
                import_id,
                prepared.images,
                storage_dir=image_storage_dir,
            )

        except Exception:

            logger.warning(
                "PDF import image cleanup deferred"
            )

    return outcome
