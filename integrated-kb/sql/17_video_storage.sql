BEGIN;

CREATE TABLE public.video_storage_locations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    kind VARCHAR(10) NOT NULL
        CHECK (kind IN ('video', 'hls')),

    root_key VARCHAR(64) NOT NULL
        CHECK (root_key ~ '^[a-z][a-z0-9_-]{0,63}$'),

    relative_path TEXT NOT NULL DEFAULT ''
        CHECK (length(relative_path) <= 1024),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (root_key, relative_path),
    UNIQUE (id, kind)
);

INSERT INTO public.video_storage_locations
    (id, kind, root_key, relative_path)
VALUES
    (
        '17000000-0000-4000-8000-000000000001',
        'video',
        'legacy_video',
        ''
    ),
    (
        '17000000-0000-4000-8000-000000000002',
        'hls',
        'legacy_hls',
        ''
    );

CREATE TABLE public.video_storage_settings (
    kind VARCHAR(10) PRIMARY KEY
        CHECK (kind IN ('video', 'hls')),

    location_id UUID NOT NULL,

    revision BIGINT NOT NULL DEFAULT 1
        CHECK (revision > 0),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    FOREIGN KEY (location_id, kind)
        REFERENCES public.video_storage_locations(id, kind)
        ON DELETE RESTRICT
);

INSERT INTO public.video_storage_settings
    (kind, location_id)
VALUES
    (
        'video',
        '17000000-0000-4000-8000-000000000001'
    ),
    (
        'hls',
        '17000000-0000-4000-8000-000000000002'
    );

ALTER TABLE public.video_uploads
    ADD COLUMN video_storage_id UUID NOT NULL
        DEFAULT '17000000-0000-4000-8000-000000000001',

    ADD COLUMN hls_storage_id UUID NOT NULL
        DEFAULT '17000000-0000-4000-8000-000000000002',

    ADD COLUMN video_storage_kind VARCHAR(10)
        GENERATED ALWAYS AS ('video'::varchar) STORED,

    ADD COLUMN hls_storage_kind VARCHAR(10)
        GENERATED ALWAYS AS ('hls'::varchar) STORED;

ALTER TABLE public.video_uploads
    ADD CONSTRAINT fk_video_storage_location
        FOREIGN KEY (video_storage_id, video_storage_kind)
        REFERENCES public.video_storage_locations(id, kind)
        ON DELETE RESTRICT,

    ADD CONSTRAINT fk_hls_storage_location
        FOREIGN KEY (hls_storage_id, hls_storage_kind)
        REFERENCES public.video_storage_locations(id, kind)
        ON DELETE RESTRICT;

CREATE INDEX ix_video_uploads_video_storage
    ON public.video_uploads(video_storage_id);

CREATE INDEX ix_video_uploads_hls_storage
    ON public.video_uploads(hls_storage_id);

CREATE TABLE public.video_storage_migrations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    kind VARCHAR(10) NOT NULL
        CHECK (kind IN ('video', 'hls')),

    source_location_id UUID NOT NULL,
    target_location_id UUID NOT NULL,

    requested_by UUID
        REFERENCES public.users(id) ON DELETE SET NULL,

    status VARCHAR(24) NOT NULL DEFAULT 'pending'
        CHECK (
            status IN (
                'pending',
                'copying',
                'verifying',
                'switching',
                'completed',
                'failed',
                'cancelled'
            )
        ),

    total_files BIGINT NOT NULL DEFAULT 0
        CHECK (total_files >= 0),

    copied_files BIGINT NOT NULL DEFAULT 0
        CHECK (copied_files >= 0),

    total_bytes BIGINT NOT NULL DEFAULT 0
        CHECK (total_bytes >= 0),

    copied_bytes BIGINT NOT NULL DEFAULT 0
        CHECK (copied_bytes >= 0),

    error_code VARCHAR(80),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,

    CHECK (source_location_id <> target_location_id),
    CHECK (copied_files <= total_files),
    CHECK (copied_bytes <= total_bytes),

    FOREIGN KEY (source_location_id, kind)
        REFERENCES public.video_storage_locations(id, kind)
        ON DELETE RESTRICT,

    FOREIGN KEY (target_location_id, kind)
        REFERENCES public.video_storage_locations(id, kind)
        ON DELETE RESTRICT
);

CREATE UNIQUE INDEX ix_video_storage_one_active_migration
    ON public.video_storage_migrations(kind)
    WHERE status IN (
        'pending',
        'copying',
        'verifying',
        'switching'
    );

CREATE TABLE video_storage_migration_files (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),

    migration_id uuid NOT NULL
        REFERENCES video_storage_migrations(id)
        ON DELETE RESTRICT,

    video_id uuid NOT NULL,

    relative_path text NOT NULL
        CHECK (
            length(relative_path) BETWEEN 1 AND 1024
        ),

    byte_size bigint NOT NULL
        CHECK (byte_size > 0),

    sha256 varchar(64)
        CHECK (
            sha256 IS NULL
            OR sha256 ~ '^[0-9a-f]{64}$'
        ),

    status varchar(20) NOT NULL DEFAULT 'pending'
        CHECK (
            status IN (
                'pending',
                'copying',
                'verified',
                'failed'
            )
        ),

    cleanup_status varchar(20) NOT NULL
        DEFAULT 'retained'
        CHECK (
            cleanup_status IN (
                'retained',
                'deleted',
                'failed'
            )
        ),

    attempts integer NOT NULL DEFAULT 0
        CHECK (attempts >= 0),

    error_code varchar(80),

    created_at timestamptz NOT NULL DEFAULT now(),

    verified_at timestamptz,

    deleted_at timestamptz,

    UNIQUE (migration_id, relative_path),

    CHECK (
        status <> 'verified'
        OR (
            sha256 IS NOT NULL
            AND verified_at IS NOT NULL
        )
    ),

    CHECK (
        cleanup_status <> 'deleted'
        OR (
            status = 'verified'
            AND deleted_at IS NOT NULL
        )
    )
);

CREATE INDEX ix_video_storage_migration_files_status
    ON video_storage_migration_files (
        migration_id, status
    );

CREATE INDEX ix_video_storage_migration_files_video
    ON video_storage_migration_files (
        video_id
    );

COMMIT;
