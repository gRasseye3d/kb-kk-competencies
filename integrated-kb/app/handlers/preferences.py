"""Authenticated personal display preferences."""

from .. import access, db
from ..utils import json_response


TREE_MODES = frozenset({
    "classic",
    "article_type",
    "competency",
})


def register(router):
    router.route(
        "GET", "/api/preferences"
    )(get_preferences)

    router.route(
        "PUT", "/api/preferences"
    )(update_preferences)


def get_preferences(req):
    if not req.user:
        raise PermissionError(
            "Authentication required"
        )

    row = db.query(
        """SELECT tree_view_mode
           FROM users
           WHERE id=%s AND is_active""",
        (req.user["user_id"],),
        one=True,
    )

    if not row:
        raise PermissionError(
            "User unavailable"
        )

    return json_response({
        "tree_view_mode": row["tree_view_mode"]
    })


def update_preferences(req):
    data = access.csrf(req)

    if set(data) != {"csrf", "tree_view_mode"}:
        raise ValueError(
            "Invalid preferences payload"
        )

    mode = data["tree_view_mode"]

    if not isinstance(mode, str) or mode not in TREE_MODES:
        raise ValueError(
            "Invalid tree view mode"
        )

    with db.transaction() as conn:
        updated = db.execute(
            """UPDATE users
               SET tree_view_mode=%s
               WHERE id=%s AND is_active""",
            (mode, req.user["user_id"]),
            conn=conn,
        )

        if updated != 1:
            raise PermissionError(
                "User unavailable"
            )

    return json_response({
        "ok": True,
        "tree_view_mode": mode,
    })
