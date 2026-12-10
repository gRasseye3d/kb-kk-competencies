"""Authenticated article type catalog."""

from .. import db
from ..utils import json_response


def register(router):
    router.route(
        "GET", "/api/article-types"
    )(catalog)


def catalog(req):
    if not req.user:
        raise PermissionError("Authentication required")

    return json_response(db.query(
        """SELECT id,code,name,position
           FROM article_types
           WHERE is_active
           ORDER BY position,name,id"""
    ))
