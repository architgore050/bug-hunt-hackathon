-- 0039_review_unplanned_severity.sql: reviewer-owned severity for unplanned findings.
--
-- An unplanned_valid decision awards a defect that is not in the ground-truth
-- catalogue. Its base points used to come from the participant's own
-- requested payload (claimed_severity), which let a report ask for the
-- highest severity band. The reviewer now owns that choice: the decision
-- endpoint records it here, the evaluator reads only this column, and a
-- missing value defaults to medium. The participant payload is never read
-- for points.
--
-- Additive expand migration, forward-only: one nullable column plus a
-- validated domain. Existing review rows stay valid (NULL = not an
-- unplanned decision, or an older row that falls back to the default).
-- Applied by scripts/migrate.sh.

ALTER TABLE app.reviews
    ADD COLUMN IF NOT EXISTS unplanned_severity VARCHAR(10);

ALTER TABLE app.reviews
    DROP CONSTRAINT IF EXISTS app_reviews_unplanned_severity_check;

ALTER TABLE app.reviews
    ADD CONSTRAINT app_reviews_unplanned_severity_check
    CHECK (unplanned_severity IS NULL OR unplanned_severity IN ('low', 'medium', 'high', 'critical'));

COMMENT ON COLUMN app.reviews.unplanned_severity IS
    'Reviewer-chosen severity band for an unplanned_valid award; the evaluator uses it as the base-point band and never the participant payload. NULL falls back to medium.';
