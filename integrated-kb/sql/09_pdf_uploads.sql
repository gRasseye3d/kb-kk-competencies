-- PDF uploads for kb-kk
-- Migration 09
-- PostgreSQL 16

BEGIN;

CREATE TABLE IF NOT EXISTS pdf_uploads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    uploaded_by UUID NOT NULL
        REFERENCES users(id) ON DELETE RESTRICT,

    page_id UUID
        REFERENCES pages(id) ON DELETE RESTRICT,

    filename TEXT NOT NULL,

    storage_name TEXT NOT NULL UNIQUE,

    media_type VARCHAR(32) NOT NULL
        DEFAULT 'application/pdf',

    byte_size BIGINT NOT NULL,

    checksum_sha256 CHAR(64) NOT NULL,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT now(),

    CONSTRAINT pdf_uploads_media_type_check
        CHECK (media_type = 'application/pdf'),

    CONSTRAINT pdf_uploads_byte_size_check
        CHECK (byte_size > 0 AND byte_size <= 52428800),

    CONSTRAINT pdf_uploads_storage_name_check
        CHECK (storage_name ~ '^[0-9a-f]{32}\.pdf$'),

    CONSTRAINT pdf_uploads_checksum_check
        CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS idx_pdf_uploads_page
    ON pdf_uploads(page_id);

CREATE INDEX IF NOT EXISTS idx_pdf_uploads_uploader
    ON pdf_uploads(uploaded_by);

COMMIT;
