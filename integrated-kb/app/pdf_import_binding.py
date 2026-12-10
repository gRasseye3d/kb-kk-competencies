"""Transactional metadata access for imported PDF materials."""

from . import db
from .pdf_import_repository import normalize_uuid


def normalize_ids(values):
    """Return unique UUID identifiers in deterministic order."""

    if not isinstance(values, (set, frozenset, list, tuple)):
        raise ValueError("Invalid material identifiers")

    return sorted({
        normalize_uuid(value)
        for value in values
    })


def load_image_materials(conn, image_ids, *, require_all=True):
    """Resolve image identifiers to their owning imports."""

    if conn is None:
        raise ValueError("Transaction required")

    image_ids = normalize_ids(image_ids)

    if not image_ids:
        return {}

    rows = db.query(
        """
        SELECT
            id,
            import_id
        FROM pdf_import_images
        WHERE id = ANY(%s::uuid[])
        ORDER BY id
        """,
        (image_ids,),
        conn=conn,
    )

    result = {
        str(row["id"]): row
        for row in rows
    }

    if require_all and set(result) != set(image_ids):
        raise PermissionError("Image reference not found")

    return result


def resolve_import_ids(conn, pdf_ids, image_ids, *, require_all_images=True):
    """Find imports referenced by PDF attachments or images."""

    if conn is None:
        raise ValueError("Transaction required")

    pdf_ids = normalize_ids(pdf_ids)

    images = load_image_materials(
        conn,
        image_ids,
        require_all=require_all_images,
    )

    import_ids = {
        normalize_uuid(row["import_id"])
        for row in images.values()
    }

    if pdf_ids:

        rows = db.query(
            """
            SELECT id
            FROM pdf_imports
            WHERE pdf_id = ANY(%s::uuid[])
            ORDER BY id
            """,
            (pdf_ids,),
            conn=conn,
        )

        import_ids.update(
            normalize_uuid(row["id"])
            for row in rows
        )

    return sorted(import_ids)


def lock_import_materials(
    conn,
    import_ids,
    additional_pdf_ids=None,
):
    """Lock imports, then all referenced PDFs in UUID order."""

    if conn is None:
        raise ValueError("Transaction required")

    import_ids = normalize_ids(import_ids)

    pdf_ids = set(
        normalize_ids(
            [] if additional_pdf_ids is None
            else additional_pdf_ids
        )
    )

    if import_ids:
        locked_imports = db.query(
            """
            SELECT id, pdf_id
            FROM pdf_imports
            WHERE id = ANY(%s::uuid[])
            ORDER BY id
            FOR UPDATE
            """,
            (import_ids,),
            conn=conn,
        )

        if {
            str(row["id"])
            for row in locked_imports
        } != set(import_ids):
            raise PermissionError(
                "Import reference not found"
            )

        pdf_ids.update(
            normalize_uuid(row["pdf_id"])
            for row in locked_imports
        )

    if pdf_ids:
        ordered_pdf_ids = sorted(pdf_ids)

        locked_pdfs = db.query(
            """
            SELECT id
            FROM pdf_uploads
            WHERE id = ANY(%s::uuid[])
            ORDER BY id
            FOR UPDATE
            """,
            (ordered_pdf_ids,),
            conn=conn,
        )

        if {
            str(row["id"])
            for row in locked_pdfs
        } != pdf_ids:
            raise PermissionError(
                "PDF reference not found"
            )

    if not import_ids:
        return {}

    rows = db.query(
        """
        SELECT
            i.id,
            i.pdf_id,
            i.space_id,
            i.status,
            i.revision,
            i.preview_html,
            i.expires_at <= clock_timestamp() AS expired,
            p.uploaded_by,
            p.page_id
        FROM pdf_imports AS i
        JOIN pdf_uploads AS p
            ON p.id = i.pdf_id
        WHERE i.id = ANY(%s::uuid[])
        ORDER BY i.id
        """,
        (import_ids,),
        conn=conn,
    )

    result = {
        str(row["id"]): row
        for row in rows
    }

    if set(result) != set(import_ids):
        raise PermissionError(
            "Import material not found"
        )

    return result


def validate_import_ownership(
    conn,
    user,
    page_id,
    space_id,
    imports,
):
    """Authorize all locked imports before reporting any lifecycle conflict."""

    from . import access

    if conn is None:
        raise ValueError("Transaction required")

    if not user:
        raise PermissionError("Authentication required")

    user_id = normalize_uuid(user["user_id"])
    page_id = normalize_uuid(page_id)
    space_id = normalize_uuid(space_id)

    if not isinstance(imports, dict):
        raise ValueError("Invalid import metadata")

    if not imports:
        return []

    page = db.query(
        """
        SELECT *
        FROM pages
        WHERE id = %s
        """,
        (page_id,),
        one=True,
        conn=conn,
    )

    if (
        page is None
        or str(page["space_id"]) != space_id
        or not access.page(
            user,
            page,
            write=True,
            conn=conn,
        )
    ):
        raise PermissionError("Page access denied")

    pending = []

    for import_id in sorted(imports):

        job = imports[import_id]

        if normalize_uuid(job["id"]) != import_id:
            raise ValueError("Import metadata mismatch")

        if str(job["space_id"]) != space_id:
            raise PermissionError(
                "Import belongs to another space"
            )

        status = job["status"]
        bound_page = job["page_id"]

        if status == "saved":

            if (
                bound_page is None
                or str(bound_page) != page_id
            ):
                raise PermissionError(
                    "Import belongs to another page"
                )

            continue

        if str(job["uploaded_by"]) != user_id:
            raise PermissionError(
                "Import ownership mismatch"
            )

        if bound_page is not None:
            raise PermissionError(
                "Import already bound to a page"
            )

        pending.append(import_id)

    return pending


def validate_preview_materials(
    imports,
    image_materials,
    pdf_ids,
    image_ids,
):
    """Validate submitted material references against locked imports."""

    from .pdf_image_references import extract_pdf_image_ids
    from .pdf_links import extract_pdf_ids

    pdf_ids = set(normalize_ids(pdf_ids))
    image_ids = set(normalize_ids(image_ids))

    if not isinstance(imports, dict):
        raise ValueError("Invalid import metadata")

    if not isinstance(image_materials, dict):
        raise ValueError("Invalid image metadata")

    if set(image_materials) != image_ids:
        raise PermissionError(
            "Image metadata mismatch"
        )

    images_by_import = {
        import_id: set()
        for import_id in imports
    }

    for image_id in sorted(image_ids):

        material = image_materials[image_id]

        if normalize_uuid(material["id"]) != image_id:
            raise ValueError(
                "Image identifier mismatch"
            )

        import_id = normalize_uuid(
            material["import_id"]
        )

        if import_id not in imports:
            raise PermissionError(
                "Image import not found"
            )

        images_by_import[import_id].add(
            image_id
        )

    for import_id in sorted(imports):

        job = imports[import_id]

        if normalize_uuid(job["id"]) != import_id:
            raise ValueError(
                "Import identifier mismatch"
            )

        pdf_id = normalize_uuid(job["pdf_id"])

        submitted_images = images_by_import[
            import_id
        ]

        if (
            pdf_id not in pdf_ids
            and not submitted_images
        ):
            raise ValueError(
                "Unreferenced import metadata"
            )

        if job["status"] == "saved":
            continue

        if job["status"] != "ready":
            raise PermissionError(
                "Import is not ready"
            )

        if pdf_id not in pdf_ids:
            raise ValueError(
                "Original PDF attachment required"
            )

        preview = job["preview_html"]

        if not isinstance(preview, str) or not preview:
            raise ValueError(
                "Import preview unavailable"
            )

        if extract_pdf_ids(preview) != {pdf_id}:
            raise ValueError(
                "Invalid preview PDF attachment"
            )

        allowed_images = extract_pdf_image_ids(
            preview
        )

        if not submitted_images.issubset(
            allowed_images
        ):
            raise PermissionError(
                "Image is not present in current preview"
            )


MAX_IMPORT_REVISION = 2147483647


class ImportRevisionConflict(RuntimeError):
    """Import changed after the submitted preview was loaded."""


def normalize_import_revisions(revisions):
    """Validate expected revisions supplied by the client."""

    if not isinstance(revisions, dict):
        raise ValueError("Invalid import revisions")

    result = {}

    for raw_id, revision in revisions.items():

        if not isinstance(raw_id, str):
            raise ValueError("Invalid import identifier")

        import_id = normalize_uuid(raw_id)

        if raw_id != import_id:
            raise ValueError("Invalid import identifier format")

        if import_id in result:
            raise ValueError("Duplicate import identifier")

        if (
            type(revision) is not int
            or revision < 0
            or revision > MAX_IMPORT_REVISION
        ):
            raise ValueError("Invalid import revision")

        result[import_id] = revision

    return result


def validate_import_revisions(
    imports,
    pending_import_ids,
    expected_revisions,
):
    """Require current revisions for every newly bound import."""

    if not isinstance(imports, dict):
        raise ValueError("Invalid import metadata")

    pending = set(
        normalize_ids(pending_import_ids)
    )

    expected = normalize_import_revisions(
        expected_revisions
    )

    actual_pending = {
        import_id
        for import_id, job in imports.items()
        if job["status"] != "saved"
    }

    if pending != actual_pending:
        raise ValueError(
            "Pending import metadata mismatch"
        )

    if set(expected) != pending:
        raise ImportRevisionConflict(
            "Expected import revisions mismatch"
        )

    for import_id in sorted(pending):

        job = imports[import_id]

        if normalize_uuid(job["id"]) != import_id:
            raise ValueError(
                "Import identifier mismatch"
            )

        if job["page_id"] is not None:
            raise ImportRevisionConflict(
                "Import already bound"
            )

        if job["expired"]:
            raise ImportRevisionConflict(
                "Import has expired"
            )

        if job["status"] != "ready":
            raise ImportRevisionConflict("Import is not ready")

        if job["revision"] != expected[import_id]:
            raise ImportRevisionConflict(
                "Import revision conflict"
            )


def recheck_pending_imports(
    conn,
    user_id,
    space_id,
    expected_revisions,
):
    """Recheck locked pending imports immediately before binding."""

    if conn is None:
        raise ValueError("Transaction required")

    user_id = normalize_uuid(user_id)
    space_id = normalize_uuid(space_id)

    expected = normalize_import_revisions(
        expected_revisions
    )

    if not expected:
        return

    import_ids = sorted(expected)

    rows = db.query(
        """
        SELECT
            i.id,
            i.status,
            i.revision,
            i.space_id,
            i.expires_at <= clock_timestamp() AS expired,
            p.uploaded_by,
            p.page_id
        FROM pdf_imports AS i
        JOIN pdf_uploads AS p
            ON p.id = i.pdf_id
        WHERE i.id = ANY(%s::uuid[])
        ORDER BY i.id
        """,
        (import_ids,),
        conn=conn,
    )

    current = {
        str(row["id"]): row
        for row in rows
    }

    if set(current) != set(import_ids):
        raise ImportRevisionConflict(
            "Import no longer available"
        )

    for import_id in import_ids:

        job = current[import_id]

        if str(job["uploaded_by"]) != user_id:
            raise PermissionError(
                "Import ownership mismatch"
            )

        if str(job["space_id"]) != space_id:
            raise PermissionError(
                "Import belongs to another space"
            )

        if job["status"] != "ready":
            raise ImportRevisionConflict(
                "Import is no longer ready"
            )

        if job["page_id"] is not None:
            raise ImportRevisionConflict(
                "Import already bound"
            )

        if job["expired"]:
            raise ImportRevisionConflict(
                "Import has expired"
            )

        if job["revision"] != expected[import_id]:
            raise ImportRevisionConflict(
                "Import revision conflict"
            )

def bind_page_imports(
    conn,
    user,
    page_id,
    space_id,
    html,
    expected_revisions,
):
    """Bind PDF materials within the caller's article transaction.

    The caller must commit or roll back the entire article save.
    """

    from .pdf_links import (
        extract_pdf_ids,
        bind_page_pdfs,
    )

    from .pdf_image_references import (
        extract_pdf_image_ids,
    )

    if conn is None:
        raise ValueError("Transaction required")

    if not user:
        raise PermissionError("Authentication required")

    if not isinstance(html, str):
        raise ValueError("Invalid article HTML")

    user_id = normalize_uuid(user["user_id"])
    page_id = normalize_uuid(page_id)
    space_id = normalize_uuid(space_id)

    expected = normalize_import_revisions(
        expected_revisions
    )

    pdf_ids = extract_pdf_ids(html)
    image_ids = extract_pdf_image_ids(html)

    import_ids = resolve_import_ids(
        conn,
        pdf_ids,
        image_ids,
        # A stale preview can refer to an image already removed by OCR review.
        # Authorize all extant references and check the locked token before
        # requiring every image to still exist in the current preview.
        require_all_images=False,
    )

    imports = lock_import_materials(
        conn,
        import_ids,
        additional_pdf_ids=pdf_ids,
    )

    pending = validate_import_ownership(
        conn,
        user,
        page_id,
        space_id,
        imports,
    )

    validate_import_revisions(
        imports,
        pending,
        expected,
    )

    image_materials = load_image_materials(
        conn,
        image_ids,
    )

    validate_preview_materials(
        imports,
        image_materials,
        pdf_ids,
        image_ids,
    )

    recheck_pending_imports(
        conn,
        user_id,
        space_id,
        expected,
    )

    # Reuse the existing attachment ownership checks.
    bind_page_pdfs(
        conn,
        page_id,
        user_id,
        html,
    )

    saved_ids = []

    for import_id in sorted(pending):

        revision = expected[import_id]

        if revision >= MAX_IMPORT_REVISION:
            raise ImportRevisionConflict(
                "Import revision limit reached"
            )

        saved = db.query(
            """
            UPDATE pdf_imports AS i
            SET status = 'saved',
                revision = i.revision + 1,
                updated_at = clock_timestamp()
            FROM pdf_uploads AS p
            WHERE i.id = %s
              AND i.pdf_id = p.id
              AND i.space_id = %s
              AND i.status = 'ready'
              AND i.revision = %s
              AND i.expires_at > clock_timestamp()
              AND p.uploaded_by = %s
              AND p.page_id = %s
            RETURNING i.id, i.revision
            """,
            (
                import_id,
                space_id,
                revision,
                user_id,
                page_id,
            ),
            one=True,
            conn=conn,
        )

        if saved is None:
            raise ImportRevisionConflict(
                "Import changed before binding"
            )

        saved_ids.append(
            str(saved["id"])
        )

    return saved_ids
