-- 0041_event_cap_defaults.sql: align the event cap column defaults.
--
-- 0001 created app.events with max_participants DEFAULT 50 and max_teams
-- DEFAULT 12. The platform's cap defaults are now 1000/1000 (EventIn in
-- backend/app/routers/admin.py, the Event ORM mirror in
-- backend/app/models_app.py, and the seeded Fall Back preset in
-- backend/seed.py), so the schema default must agree: an INSERT that omits
-- the two columns must not silently default a new event to the old numbers.
--
-- ALTER COLUMN ... SET DEFAULT is idempotent (re-running sets the same value)
-- and additive: existing rows keep their stored caps, only future inserts
-- that omit the columns change. Forward-only. Applied by scripts/migrate.sh.

ALTER TABLE app.events ALTER COLUMN max_participants SET DEFAULT 1000;
ALTER TABLE app.events ALTER COLUMN max_teams SET DEFAULT 1000;
