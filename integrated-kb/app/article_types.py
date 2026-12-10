"""Revision-local article type selection."""

import uuid

from . import db


def choose(data, previous=None, conn=None):
    previous = previous or {}
    old = previous.get("article_type_id")

    if "article_type_id" not in data:
        return old

    value = data["article_type_id"]

    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError("Invalid article type")

    try:
        selected = str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid article type") from None

    if old is not None and selected == str(old):
        return old

    row = db.query(
        """SELECT id FROM article_types
           WHERE id=%s AND is_active""",
        (selected,),
        one=True,
        conn=conn,
    )

    if not row:
        raise ValueError("Unknown or inactive article type")

    return row["id"]


def project(revision):
    revision = revision or {}

    return {
        "article_type_id": revision.get("article_type_id"),
        "article_type_name": revision.get("article_type_name"),
    }
