"""Database access and authorization for imported PDF images."""

from . import access, db
from .pdf_import_repository import normalize_uuid
from .pdf_import_prepare import extract_image_sources


IMAGE_SELECT = """
    SELECT
        img.id,
        img.import_id,
        img.storage_name,
        img.media_type,
        img.width,
        img.height,
        img.byte_size,
        img.checksum_sha256,
        i.pdf_id,
        i.space_id,
        i.status,
        i.preview_html,
        i.expires_at <= clock_timestamp() AS expired,
        p.uploaded_by,
        p.page_id
    FROM pdf_import_images AS img
    JOIN pdf_imports AS i
        ON i.id = img.import_id
    JOIN pdf_uploads AS p
        ON p.id = i.pdf_id
"""


def get_image(image_id, *, conn=None):
    """Return internal image metadata."""

    image_id = normalize_uuid(image_id)

    return db.query(
        IMAGE_SELECT + " WHERE img.id = %s",
        (image_id,),
        one=True,
        conn=conn,
    )


def get_accessible_image(user, image_id, *, conn=None):
    """Return image metadata only when access is permitted."""

    if not user:
        return None

    try:
        image_id = normalize_uuid(image_id)
        user_id = normalize_uuid(user["user_id"])
    except (ValueError, KeyError, TypeError):
        return None

    if conn is None:
        with db.transaction() as own:
            return get_accessible_image(
                user,
                image_id,
                conn=own,
            )

    image = get_image(
        image_id,
        conn=conn,
    )

    if image is None:
        return None

    status = image["status"]
    page_id = image["page_id"]

    if status == "ready":

        if page_id is not None:
            return None

        if image["expired"]:
            return None

        if str(image["uploaded_by"]) != user_id:
            return None

        if not access.space(
            user,
            image["space_id"],
            write=True,
            conn=conn,
        ):
            return None

        html = image["preview_html"]

        if not isinstance(html, str) or not html:
            return None

        try:
            sources = extract_image_sources(html)
        except ValueError:
            return None

        expected_url = "/api/pdf-images/" + image_id

        if expected_url not in sources:
            return None

    elif status == "saved":

        if page_id is None:
            return None

        page = db.query(
            "SELECT * FROM pages WHERE id = %s",
            (page_id,),
            one=True,
            conn=conn,
        )

        if page is None:
            return None

        if str(page["space_id"]) != str(image["space_id"]):
            return None

        if not access.page(
            user,
            page,
            conn=conn,
        ):
            return None

    else:
        return None

    return {
        "id": str(image["id"]),
        "storage_name": image["storage_name"],
        "media_type": image["media_type"],
        "width": image["width"],
        "height": image["height"],
        "byte_size": image["byte_size"],
        "checksum_sha256": image["checksum_sha256"],
    }
