-- 0037_participant_import_batches.sql: bulk participant import ledger (ADM-GAP-03).
--
-- One row per COMMITTED import file. The UNIQUE (event_id, source_hash)
-- constraint makes a re-uploaded or retried identical file idempotent: the
-- commit path detects the existing batch and returns its stored result instead
-- of re-applying, so a retry can never create duplicate users or memberships
-- (ADM-GAP-03 acceptance criterion 9). The original file is never retained;
-- only its sha256, safe counts and a per-row result report (no credentials)
-- are stored (criterion 10/11).
--
-- Write surface: staff/admin only (the import endpoints run on the staff app's
-- admin_api session). The participant process (app_api) has no route to this
-- table; the explicit app_api quartet below is the DML-only end state and is
-- inert for the participant surface, matching the 0036 convention.
--
-- Additive expand migration, forward-only: no existing table or column is
-- modified or removed. Applied by scripts/migrate.sh as pgadmin.

CREATE TABLE IF NOT EXISTS app.participant_import_batches (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES app.tenants (id),
    event_id UUID NOT NULL REFERENCES app.events (id),
    actor_id UUID NOT NULL REFERENCES app.users (id),
    -- sha256 (hex) of the exact uploaded bytes; the idempotency key
    source_hash VARCHAR(80) NOT NULL,
    filename VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'committed',
    total_rows INTEGER NOT NULL,
    accepted_rows INTEGER NOT NULL,
    skipped_rows INTEGER NOT NULL,
    created_teams INTEGER NOT NULL DEFAULT 0,
    -- per-row result report: [{row, status, error_code}] (no PII beyond the
    -- submitted email, never passwords or internal ids)
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT participant_import_batches_hash_key UNIQUE (event_id, source_hash)
);

CREATE INDEX IF NOT EXISTS ix_participant_import_batches_event
    ON app.participant_import_batches (event_id, created_at DESC);

COMMENT ON TABLE app.participant_import_batches IS
    'ADM-GAP-03 bulk participant import audit + idempotency ledger (staff/admin write)';

-- app_api holds DML only (F-D-06/07); the bootstrap default privileges also
-- cover this table, but the explicit quartet is the grant of record (0036
-- convention). Do NOT widen to GRANT ALL.
GRANT SELECT, INSERT, UPDATE, DELETE ON app.participant_import_batches TO app_api;
GRANT ALL PRIVILEGES ON app.participant_import_batches TO gt_admin, scheduler;