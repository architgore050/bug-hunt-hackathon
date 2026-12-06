"use strict";
// Organizer-side hidden test for P2-12 (BUG-24). Generated artifact.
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

test("TC-P2-12: Page 2 skips rows when a custom page size is used", async () => {
  const app = await startApp();
  try {
const all = await app.call("GET", "/api/notes?limit=100");
const orderedIds = all.body.notes.map((n) => n.id);
const first = await app.call("GET", "/api/notes?limit=5&page=1");
const second = await app.call("GET", "/api/notes?limit=5&page=2");
assert.equal(first.body.page.offset, 0);
assert.equal(second.body.page.offset, 5, "the offset follows the requested page size");
assert.deepEqual(second.body.notes.map((n) => n.id), orderedIds.slice(5, 10), "page two is the next slice");
const seen = [...first.body.notes, ...second.body.notes].map((n) => n.id);
assert.equal(new Set(seen).size, 10, "no overlap and no gap");
  } finally {
    await app.close();
  }
});
