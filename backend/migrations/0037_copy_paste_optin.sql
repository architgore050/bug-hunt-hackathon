-- 0037_copy_paste_optin.sql: per-level copy/paste opt-in + runtime penalty %.
--
-- Product rule: no platform-provided coding agent; copy/paste is blocked by
-- default in every level workspace; a participant may, per level, explicitly
-- accept a penalty to enable copy/paste for THAT level only (modal choice;
-- declining keeps working blocked; the next level starts blocked again).
--
-- The penalty percent is a SINGLE SOURCE OF TRUTH stored in
-- app.copy_paste_settings (one singleton row, default 25), read at scoring
-- time and served to participants; it is NOT hardcoded in code or UI. An
-- organizer changes it at runtime (admin + step-up, audited). The penalty
-- reduces that level's points transparently WITHOUT rewriting any ledger
-- row: append-only kind='award' entries for an opted-in (stage, team) are
-- appended scaled by 1 - penalty/100 (see backend/app/copy_paste.py);
-- reversal/adjustment/penalty/bonus entries are never scaled, and existing
-- rows are never UPDATEd or DELETEd.
--
-- The server owns all truth: opt-ins are recorded server-side keyed per
-- (stage, team); a client cannot assert an opt-in or a penalty value.
--
-- Forward-only, expand-only. Append-only + tenant scoping mirror the
-- existing app tables. Grants are minimal here; scripts/dev_db.sh and
-- scripts/ci_bootstrap_db.sh converge the final grant matrix (the runtime
-- participant role reads; the admin-plane role writes settings; the
-- evaluator reads) exactly like app.feature_flags.

CREATE TABLE IF NOT EXISTS app.copy_paste_settings (
    -- singleton row (id is always TRUE); one source of truth for penalty %
    id                BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    penalty_percent   NUMERIC(5, 2) NOT NULL DEFAULT 25
                      CHECK (penalty_percent >= 0 AND penalty_percent <= 100),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by        UUID
);
-- updated_by carries no FK: seed/reset flows clear users while settings
-- persist; the acting operator is recorded in the audit entry.

CREATE TABLE IF NOT EXISTS app.copy_paste_optins (
    id            UUID PRIMARY KEY,
    tenant_id     UUID NOT NULL,
    event_id      UUID NOT NULL,
    stage_id      UUID NOT NULL,
    team_id       UUID NOT NULL,
    accepted_by   UUID NOT NULL,
    accepted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- per-level only: one accepted opt-in per (stage, team); it never
    -- carries over to another level, and the next level starts blocked.
    CONSTRAINT uq_copy_paste_optin_stage_team UNIQUE (stage_id, team_id)
);
CREATE INDEX IF NOT EXISTS ix_app_copy_paste_optins_team_stage
    ON app.copy_paste_optins (team_id, stage_id);
CREATE INDEX IF NOT EXISTS ix_app_copy_paste_optins_event
    ON app.copy_paste_optins (event_id);

COMMENT ON TABLE app.copy_paste_settings IS
    'Single source of truth for copy/paste penalty %; admin + step-up writes; read at scoring time.';
COMMENT ON TABLE app.copy_paste_optins IS
    'Per-level copy/paste opt-in accepted by a team; server-owned; append-only.';

INSERT INTO app.copy_paste_settings (id, penalty_percent)
VALUES (TRUE, 25)
ON CONFLICT (id) DO NOTHING;

-- Minimal grants; the bootstrap grant blocks converge the full matrix.
GRANT SELECT ON app.copy_paste_settings TO app_api, admin_api, evaluator_app;
GRANT SELECT, INSERT ON app.copy_paste_optins TO app_api, admin_api;
GRANT SELECT ON app.copy_paste_optins TO evaluator_app;
GRANT INSERT, UPDATE ON app.copy_paste_settings TO admin_api;
