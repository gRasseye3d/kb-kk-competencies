BEGIN;

CREATE TABLE pdf_imports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    pdf_id UUID NOT NULL UNIQUE
        REFERENCES pdf_uploads(id) ON DELETE RESTRICT,

    space_id UUID NOT NULL
        REFERENCES spaces(id) ON DELETE RESTRICT,

    status VARCHAR(16) NOT NULL DEFAULT 'queued',

    revision INTEGER NOT NULL DEFAULT 0,

    title VARCHAR(500),
    preview_html TEXT,
    page_count INTEGER,

    warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    scan_candidates JSONB NOT NULL DEFAULT '[]'::jsonb,
    excluded_scan_pages JSONB NOT NULL DEFAULT '[]'::jsonb,

    worker_token UUID,
    lease_expires_at TIMESTAMPTZ,

    attempt_count INTEGER NOT NULL DEFAULT 0,

    error_code VARCHAR(64),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,

    expires_at TIMESTAMPTZ NOT NULL
        DEFAULT (now() + INTERVAL '24 hours'),

    CONSTRAINT pdf_imports_status_check CHECK (
        status IN (
            'queued',
            'processing',
            'ready',
            'failed',
            'cancelled',
            'expired',
            'saved'
        )
    ),

    CONSTRAINT pdf_imports_revision_check CHECK (
        revision >= 0
    ),

    CONSTRAINT pdf_imports_attempt_count_check CHECK (
        attempt_count >= 0
    ),

    CONSTRAINT pdf_imports_page_count_check CHECK (
        page_count IS NULL
        OR page_count BETWEEN 1 AND 300
    ),

    CONSTRAINT pdf_imports_html_size_check CHECK (
        preview_html IS NULL
        OR char_length(preview_html) <= 500000
    ),

    CONSTRAINT pdf_imports_warnings_check CHECK (
        jsonb_typeof(warnings) = 'array'
    ),

    CONSTRAINT pdf_imports_scan_candidates_check CHECK (
        jsonb_typeof(scan_candidates) = 'array'
    ),

    CONSTRAINT pdf_imports_excluded_pages_check CHECK (
        jsonb_typeof(excluded_scan_pages) = 'array'
    ),

    CONSTRAINT pdf_imports_worker_check CHECK (
        (
            status = 'processing'
            AND worker_token IS NOT NULL
            AND lease_expires_at IS NOT NULL
        )
        OR
        (
            status <> 'processing'
            AND worker_token IS NULL
            AND lease_expires_at IS NULL
        )
    ),

    CONSTRAINT pdf_imports_ready_check CHECK (
        status <> 'ready'
        OR (
            title IS NOT NULL
            AND preview_html IS NOT NULL
            AND page_count IS NOT NULL
            AND finished_at IS NOT NULL
        )
    ),

    CONSTRAINT pdf_imports_expiration_check CHECK (
        expires_at > created_at
    )
);

CREATE INDEX idx_pdf_imports_queue
    ON pdf_imports (created_at, id)
    WHERE status = 'queued';

CREATE INDEX idx_pdf_imports_lease
    ON pdf_imports (lease_expires_at)
    WHERE status = 'processing';

CREATE INDEX idx_pdf_imports_expiration
    ON pdf_imports (expires_at)
    WHERE status NOT IN ('saved', 'expired');

CREATE INDEX idx_pdf_imports_space
    ON pdf_imports (space_id);


CREATE TABLE pdf_import_images (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    import_id UUID NOT NULL
        REFERENCES pdf_imports(id) ON DELETE RESTRICT,

    source_filename TEXT NOT NULL,
    storage_name TEXT NOT NULL UNIQUE,

    media_type VARCHAR(32) NOT NULL DEFAULT 'image/png',

    width INTEGER NOT NULL,
    height INTEGER NOT NULL,

    byte_size BIGINT NOT NULL,
    checksum_sha256 CHAR(64) NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT pdf_import_images_source_unique
        UNIQUE (import_id, source_filename),

    CONSTRAINT pdf_import_images_source_name_check CHECK (
        source_filename ~ '^[0-9a-f]{64}[.]png$'
    ),

    CONSTRAINT pdf_import_images_storage_name_check CHECK (
        storage_name ~ '^[0-9a-f]{32}[.]png$'
    ),

    CONSTRAINT pdf_import_images_media_type_check CHECK (
        media_type = 'image/png'
    ),

    CONSTRAINT pdf_import_images_dimensions_check CHECK (
        width BETWEEN 1 AND 4096
        AND height BETWEEN 1 AND 4096
        AND width::BIGINT * height::BIGINT <= 12000000
    ),

    CONSTRAINT pdf_import_images_size_check CHECK (
        byte_size BETWEEN 1 AND 104857600
    ),

    CONSTRAINT pdf_import_images_checksum_check CHECK (
        checksum_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMIT;
