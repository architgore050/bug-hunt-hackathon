"use strict";
// Organizer-side hidden test for P2-13 (BUG-25). Generated artifact.
// Gate: fails on the injected build, passes on the repaired reference build.
process.env.MARINA_DB = ":memory:";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const APP_ROOT = process.env.APP_ROOT;
if (!APP_ROOT) {
  throw new Error("Set APP_ROOT to the challenge tree under test.");
}
const { startApp, registerUser, cookieMaxAge } = require(path.join(APP_ROOT, "test", "helpers", "http.js"));

test("TC-P2-13: An expired session stays signed in", async () => {
  const app = await startApp();
  try {
const { cookie, user, email } = await registerUser(app);
const { openDb } = require(path.join(APP_ROOT, "test", "helpers", "db.js"));
const db = openDb();
db.prepare("UPDATE sessions SET expires_at = ? WHERE user_id = ?").run("2020-01-01T00:00:00.000Z", user.id);
const expired = await app.call("GET", "/api/auth/me", { cookie });
assert.equal(expired.status, 401, "an expired session must be rejected");
const left = db.prepare("SELECT count(*) AS n FROM sessions WHERE user_id = ?").get(user.id).n;
assert.equal(left, 0, "the expired row is purged on the failed lookup");
const live = await app.call("POST", "/api/auth/login", { body: { email, password: "correct-horse-1" } });
assert.equal(live.status, 200, "a fresh login still works");
  } finally {
    await app.close();
  }
});
