BEGIN;

ALTER TABLE public.users
    ADD COLUMN tree_view_mode VARCHAR(20)
    NOT NULL DEFAULT 'classic';

ALTER TABLE public.users
    ADD CONSTRAINT ck_users_tree_view_mode
    CHECK (
        tree_view_mode IN (
            'classic',
            'article_type',
            'competency'
        )
    );

COMMIT;
