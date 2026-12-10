BEGIN;

CREATE TABLE public.article_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(40) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL UNIQUE,
    position INTEGER NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

INSERT INTO public.article_types
    (code, name, position)
VALUES
    ('instruction', 'Инструкция', 10),
    ('regulation', 'Регламент', 20),
    ('error_solution', 'Решение ошибки', 30),
    ('reference', 'Справочная информация', 40),
    ('article', 'Статья', 50),
    ('faq', 'FAQ', 60);

ALTER TABLE public.page_revisions
    ADD COLUMN article_type_id UUID
    REFERENCES public.article_types(id)
    ON DELETE RESTRICT;

CREATE INDEX ix_page_revisions_article_type
    ON public.page_revisions(article_type_id);

COMMIT;
