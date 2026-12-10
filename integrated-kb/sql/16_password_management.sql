-- Personal password management.
BEGIN;

ALTER TABLE public.users
    ADD COLUMN password_changed_at TIMESTAMPTZ;

CREATE TABLE public.password_change_limits (
    user_id UUID PRIMARY KEY
        REFERENCES public.users(id)
        ON DELETE CASCADE,
    window_started TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL
        CHECK (attempts BETWEEN 1 AND 6)
);

CREATE INDEX ix_sessions_user_id
    ON public.sessions(user_id);

COMMIT;
