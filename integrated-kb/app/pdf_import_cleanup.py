"""Conservative cleanup of unregistered PDF image assets."""

import logging

from dataclasses import dataclass
from pathlib import Path

from . import db

from .pdf_image_storage import (
    PDF_IMAGE_DIR,
    STORAGE_NAME,
)

from .pdf_import_repository import normalize_uuid


logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ImageCleanupResult:

    removed: int = 0
    preserved: int = 0
    deferred: int = 0
    missing: int = 0


def cleanup_unregistered_images(
    import_id,
    images,
    *,
    storage_dir=PDF_IMAGE_DIR,
):

    import_id = normalize_uuid(import_id)
    images = tuple(images)

    if not images:
        return ImageCleanupResult()

    directory = Path(storage_dir)

    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Invalid image storage directory")

    names = set()

    for image in images:

        image_id = normalize_uuid(image.id)

        if (
            not STORAGE_NAME.fullmatch(image.storage_name)
            or image.storage_name
            != image_id.replace("-", "") + ".png"
        ):
            raise ValueError("Invalid image storage name")

        if image.storage_name in names:
            raise ValueError("Duplicate image storage name")

        names.add(image.storage_name)

    removed = 0
    preserved = 0
    deferred = 0
    missing = 0

    try:

        with db.transaction() as conn:

            job = db.query(
                """
                SELECT id, status
                FROM pdf_imports
                WHERE id = %s
                FOR UPDATE
                """,
                (import_id,),
                one=True,
                conn=conn,
            )

            if (
                job is None
                or job["status"] in (
                    "queued", "processing"
                )
            ):
                return ImageCleanupResult(
                    deferred=len(images)
                )

            rows = db.query(
                """
                SELECT storage_name
                FROM pdf_import_images
                WHERE storage_name = ANY(%s::text[])
                """,
                (sorted(names),),
                conn=conn,
            )

            registered = {
                row["storage_name"]
                for row in rows
            }

            for image in images:

                name = image.storage_name

                if name in registered:
                    preserved += 1
                    continue

                path = directory / name

                try:
                    path.unlink()
                    removed += 1

                except FileNotFoundError:
                    missing += 1

                except OSError:
                    deferred += 1
                    logger.warning(
                        "PDF image cleanup deferred"
                    )

    except Exception:

        logger.warning(
            "PDF image cleanup could not be completed"
        )

        deferred = (
            len(images)
            - removed
            - preserved
            - missing
        )

    return ImageCleanupResult(
        removed=removed,
        preserved=preserved,
        deferred=deferred,
        missing=missing,
    )
