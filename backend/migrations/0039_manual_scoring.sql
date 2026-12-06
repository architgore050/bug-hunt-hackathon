-- 0039_manual_scoring.sql: event-scoped manual scoring backup.
--
-- Owner intent: if the automated scoring pipeline goes badly wrong at the
-- end of the event, organizers must be able to take over scoring by hand,
-- safely and reversibly. This migration adds:
--
-- 1. app.events.scoring_mode: 'automated' (default) or 'manual'. In manual
--    mode the evaluator routes report submissions to human review instead of
--    auto-accepting or invoking any model-assisted assessment.
-- 2. app.manual_score_actions: the idempotency record for manual ledger
--    writes. The score ledger itself stays append-only (migrations 0002/0005/
--    0023); this table only remembers which ledger entry a given
--    Idempotency-Key produced, so a retried console request replays the
--    original entry instead of appending a second one.
--
-- `ledger_entry_id` is nullable on purpose: the key is reserved first (the
-- unique insert is the concurrency primitive), the ledger entry is appended
-- second, and the reservation is linked in the same transaction. A rolled
-- back request leaves no reservation row, and a committed one always has the
-- link (the handler updates it before commit). This ordering is what keeps
-- the append-only ledger free of orphan entries when two retries race.
--
-- Additive expand migration, forward-only. Applied by scripts/migrate.sh.

ALTER TABLE app.events
    ADD COLUMN IF NOT EXISTS scoring_mode VARCHAR(20) NOT NULL DEFAULT 'automated';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_app_events_scoring_mode'
    ) THEN
        ALTER TABLE app.events
            ADD CONSTRAINT ck_app_events_scoring_mode
            CHECK (scoring_mode IN ('automated', 'manual'));
    END IF;
END $$;

COMMENT ON COLUMN app.events.scoring_mode IS
    'automated (default) runs the evaluator; manual routes report submissions to human review and enables the organizer manual scoring console.';

CREATE TABLE IF NOT EXISTS app.manual_score_actions (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES app.tenants (id),
    event_id UUID NOT NULL REFERENCES app.events (id),
    actor_id UUID NOT NULL REFERENCES app.users (id),
    idempotency_key VARCHAR(80) NOT NULL,
    -- sha256 over the canonical request body; a replay with the same key but a
    -- different body is a conflict, never a silent second score.
    request_hash VARCHAR(64) NOT NULL,
    action VARCHAR(20) NOT NULL CHECK (action IN ('award', 'penalty', 'adjustment', 'reversal')),
    -- linked in the same transaction after the append-only ledger insert.
    -- Deliberately NOT a foreign key: a FK from this bookkeeping table to the
    -- append-only ledger would make a plain TRUNCATE of the ledger fail with
    -- "cannot truncate a table referenced in a foreign key constraint" before
    -- the 0023 append-only trigger can reject it, weakening the documented
    -- truncate guard. The handler links the row in the same transaction.
    ledger_entry_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (event_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS ix_app_manual_score_actions_event_created
    ON app.manual_score_actions (event_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_app_manual_score_actions_entry
    ON app.manual_score_actions (ledger_entry_id);

-- Explicit DML grants for the runtime roles that use the table: the staff API
-- writes it as admin_api, and the participant API role keeps the normalized
-- DML quartet of migration 0024. The ledger itself remains trigger-protected.
GRANT SELECT, INSERT, UPDATE, DELETE ON app.manual_score_actions TO app_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.manual_score_actions TO admin_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.manual_score_actions TO gt_admin;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.manual_score_actions TO scheduler;
