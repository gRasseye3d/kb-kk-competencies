"""Authenticated self-service password management."""

import hashlib

from .. import access, audit, auth, db
from ..password_policy import (
    MIN_LENGTH,
    MAX_LENGTH,
    validate_new_password,
)
from ..utils import json_response


ATTEMPT_LIMIT = 5
RETRY_SECONDS = 900


def register(router):
    router.route(
        "GET", "/api/security/password"
    )(get_password_settings)

    router.route(
        "PUT", "/api/security/password"
    )(change_password)


def error(code, status="400 Bad Request", headers=None):
    return json_response(
        {"error": code},
        status,
        headers=[
            ("Cache-Control", "no-store"),
            *(headers or []),
        ],
    )


def get_password_settings(req):
    if not req.user:
        raise PermissionError("Authentication required")

    row = db.query(
        """SELECT password_changed_at,
                  COALESCE(password_hash <> '', false)
                      AS has_local_password
           FROM users
           WHERE id=%s AND is_active""",
        (req.user["user_id"],),
        one=True,
    )

    if not row:
        raise PermissionError("User unavailable")

    changed_at = row["password_changed_at"]

    return json_response({
        "can_change_password": row["has_local_password"],
        "password_changed_at": (
            changed_at.isoformat()
            if changed_at is not None
            else None
        ),
        "min_length": MIN_LENGTH,
        "max_length": MAX_LENGTH,
        "revoke_other_sessions": True,
    }, headers=[("Cache-Control", "no-store")])


def consume_attempt(conn, user_id):
    row = db.query(
        """INSERT INTO password_change_limits
               (user_id, window_started, attempts)
           VALUES (%s, statement_timestamp(), 1)
           ON CONFLICT (user_id) DO UPDATE SET
               attempts = CASE
                   WHEN password_change_limits.window_started
                        <= statement_timestamp() - interval '15 minutes'
                   THEN 1
                   ELSE LEAST(
                       password_change_limits.attempts + 1, 6
                   )
               END,
               window_started = CASE
                   WHEN password_change_limits.window_started
                        <= statement_timestamp() - interval '15 minutes'
                   THEN statement_timestamp()
                   ELSE password_change_limits.window_started
               END
           RETURNING attempts""",
        (user_id,),
        one=True,
        conn=conn,
    )

    return row["attempts"] <= ATTEMPT_LIMIT


def change_password(req):
    data = access.csrf(req)

    if set(data) != {
        "csrf",
        "current_password",
        "new_password",
        "confirm_password",
    }:
        return error("invalid_password_payload")

    current = data["current_password"]
    new = data["new_password"]
    confirmation = data["confirm_password"]

    if not all(
        isinstance(value, str)
        for value in (current, new, confirmation)
    ):
        return error("invalid_password_fields")

    # Existing passwords may predate the new length policy.
    if not current or len(current) > 4096:
        return error("invalid_current_password")

    if (
        len(new) > MAX_LENGTH
        or len(confirmation) > MAX_LENGTH
    ):
        return error("invalid_password_length")

    try:
        current.encode("utf-8")
    except UnicodeError:
        return error("invalid_password_fields")

    token = req.cookies.get(auth.cookie_name())

    if not isinstance(token, str) or not 1 <= len(token) <= 256:
        raise PermissionError("Session unavailable")

    token_hash = hashlib.sha256(
        token.encode()
    ).hexdigest()

    uid = req.user["user_id"]

    with db.transaction() as conn:

        # Same lock order as login:
        # user first, session second.
        user = db.query(
            """SELECT id, username, password_hash
               FROM users
               WHERE id=%s AND is_active
               FOR UPDATE""",
            (uid,),
            one=True,
            conn=conn,
        )

        if not user:
            raise PermissionError("User unavailable")

        session = db.query(
            """SELECT token
               FROM sessions
               WHERE token=%s
                 AND user_id=%s
                 AND csrf_token=%s
                 AND expires_at > clock_timestamp()
               FOR UPDATE""",
            (
                token_hash,
                uid,
                req.user["csrf_token"],
            ),
            one=True,
            conn=conn,
        )

        if not session:
            raise PermissionError("Session unavailable")

        if not user["password_hash"]:
            return error(
                "local_password_unavailable",
                "403 Forbidden",
            )

        try:
            validate_new_password(
                new,
                confirmation,
                current,
                user["username"],
            )
        except ValueError as exc:
            return error(str(exc))

        if not consume_attempt(conn, uid):
            return error(
                "too_many_password_attempts",
                "429 Too Many Requests",
                headers=[
                    ("Retry-After", str(RETRY_SECONDS))
                ],
            )

        if not auth.verify_password(
            current,
            user["password_hash"],
        ):
            # Normal return commits the failed attempt.
            return error("incorrect_current_password")

        changed = db.query(
            """UPDATE users
               SET password_hash=%s,
                   password_changed_at=clock_timestamp(),
                   updated_at=clock_timestamp()
               WHERE id=%s AND is_active
               RETURNING password_changed_at""",
            (auth.hash_password(new), uid),
            one=True,
            conn=conn,
        )

        if not changed:
            raise RuntimeError("Password update failed")

        revoked = db.execute(
            """DELETE FROM sessions
               WHERE user_id=%s AND token<>%s""",
            (uid, token_hash),
            conn=conn,
        )

        audit.log(
            uid,
            "user.password.change",
            "user",
            uid,
            {"revoked_sessions": revoked},
            conn=conn,
        )

        return json_response({
            "ok": True,
            "password_changed_at": (
                changed["password_changed_at"].isoformat()
            ),
            "revoked_sessions": revoked,
        }, headers=[("Cache-Control", "no-store")])
