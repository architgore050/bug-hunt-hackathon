"use strict";
// Organizer-side hidden test for P2-11 (BUG-23). Generated artifact.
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

test("TC-P2-11: Anyone can edit or delete another user's comment", async () => {
  const app = await startApp();
  try {
const owner = await registerUser(app);
const other = await registerUser(app);
const created = await app.call("POST", "/api/notes", {
  cookie: owner.cookie,
  body: { title: "Owner target", body: "body", subject: "systems" },
});
const noteId = created.body.note.id;
const comment = await app.call("POST", "/api/comments", { cookie: owner.cookie, body: { note_id: noteId, body: "mine" } });
assert.equal(comment.status, 201);
const hijack = await app.call("PUT", `/api/comments/${comment.body.comment.id}`, {
  cookie: other.cookie,
  body: { body: "hijacked" },
});
assert.equal(hijack.status, 404, "a non-owner cannot edit a comment");
const hijackDelete = await app.call("DELETE", `/api/comments/${comment.body.comment.id}`, { cookie: other.cookie });
assert.equal(hijackDelete.status, 404, "a non-owner cannot delete a comment");
const list = await app.call("GET", `/api/comments/${noteId}`);
assert.equal(list.body.comments.length, 1, "the comment survives");
assert.equal(list.body.comments[0].body, "mine", "the body is unchanged");
const own = await app.call("PUT", `/api/comments/${comment.body.comment.id}`, {
  cookie: owner.cookie,
  body: { body: "edited" },
});
assert.equal(own.status, 200, "the owner can still edit");
  } finally {
    await app.close();
  }
});
