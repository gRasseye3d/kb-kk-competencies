-- One optional competency per article revision; historical rows remain untouched.
BEGIN;
ALTER TABLE page_revisions ADD COLUMN competency_id UUID
    REFERENCES competencies(id) ON DELETE RESTRICT;
COMMIT;
