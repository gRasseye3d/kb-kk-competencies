BEGIN;

CREATE TABLE public.pdf_import_file_gc (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    storage_kind VARCHAR(8) NOT NULL,
    storage_name TEXT NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    attempt_count INTEGER NOT NULL DEFAULT 0,

    CONSTRAINT pdf_import_file_gc_unique
        UNIQUE (storage_kind, storage_name),

    CONSTRAINT pdf_import_file_gc_attempt_check
        CHECK (attempt_count >= 0),

    CONSTRAINT pdf_import_file_gc_name_check
        CHECK (
            (
                storage_kind = 'pdf'
                AND storage_name ~ '^[0-9a-f]{32}[.]pdf$'
            )
            OR
            (
                storage_kind = 'image'
                AND storage_name ~ '^[0-9a-f]{32}[.]png$'
            )
        )
);

CREATE INDEX idx_pdf_import_file_gc_due
    ON public.pdf_import_file_gc (next_attempt_at, id);

COMMIT;
