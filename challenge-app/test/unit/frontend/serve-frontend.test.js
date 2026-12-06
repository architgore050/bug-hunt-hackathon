"use strict";

// The real-backend test below opens the app database; keep it in memory so the
// suite never touches challenge-app/data/.
process.env.MARINA_DB = ":memory:";

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const { once } = require("node:events");

const { createApp, SHELL_PATHS } = require("../../../scripts/serve-frontend");

async function listen(server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return `http://127.0.0.1:${server.address().port}`;
}

function close(server) {
  return new Promise((resolve) => server.close(resolve));
}

async function startPair() {
  const seen = [];
  const backend = http.createServer((req, res) => {
    seen.push(req.url);
    if (req.url.startsWith("/api/")) {
      res.setHeader("content-type", "application/json");
      res.end(JSON.stringify({ proxied: req.url }));
      return;
    }
    // Stand-in for server.js: the shell handler stamps the asset token.
    res.setHeader("content-type", "text/html");
    res.end(`<html>stamped v2.0.0 for ${req.url}</html>`);
  });
  const backendBase = await listen(backend);
  const frontend = createApp({ backendPort: backend.address().port }).listen(0, "127.0.0.1");
  await once(frontend, "listening");
  const frontendBase = `http://127.0.0.1:${frontend.address().port}`;
  return {
    seen,
    frontendBase,
    async close() {
      await close(frontend);
      await close(backend);
    },
  };
}

test("the four HTML shells go through the backend so __ASSET_VERSION__ is stamped", async () => {
  const pair = await startPair();
  try {
    for (const shell of ["/", "/index.html", "/admin", "/admin.html"]) {
      assert.ok(SHELL_PATHS.has(shell), `${shell} is a shell path`);
      const res = await fetch(pair.frontendBase + shell);
      assert.equal(res.status, 200);
      const body = await res.text();
      assert.match(body, /stamped v2\.0\.0/, `${shell} must be served by the stamping backend`);
      assert.doesNotMatch(body, /__ASSET_VERSION__/);
    }
    assert.deepEqual(pair.seen, ["/", "/index.html", "/admin", "/admin.html"]);
  } finally {
    await pair.close();
  }
});

test("the real backend stamps every shell served through the frontend", async () => {
  // End to end within the process: the real server.js shell handler replaces
  // __ASSET_VERSION__ from package.json, and serve-frontend must not shadow it.
  const { createApp: createBackend } = require("../../../server");
  const backend = createBackend().listen(0, "127.0.0.1");
  await once(backend, "listening");
  const frontend = createApp({ backendPort: backend.address().port }).listen(0, "127.0.0.1");
  await once(frontend, "listening");
  const base = `http://127.0.0.1:${frontend.address().port}`;
  try {
    for (const shell of ["/", "/index.html", "/admin", "/admin.html"]) {
      const res = await fetch(base + shell);
      assert.equal(res.status, 200, shell);
      const body = await res.text();
      assert.doesNotMatch(body, /__ASSET_VERSION__/, `${shell} still carries the raw token`);
      assert.match(body, /v=2\.0\.0/, `${shell} carries the package version`);
    }
  } finally {
    await close(frontend);
    await close(backend);
  }
});

test("static assets stay local and API requests still proxy", async () => {
  const pair = await startPair();
  try {
    const css = await fetch(pair.frontendBase + "/styles.css");
    assert.equal(css.status, 200);
    assert.match(css.headers.get("content-type") || "", /text\/css/);
    assert.deepEqual(pair.seen, [], "a static asset must not touch the backend");

    const api = await fetch(pair.frontendBase + "/api/health");
    assert.equal(api.status, 200);
    assert.deepEqual(await api.json(), { proxied: "/api/health" });
    assert.deepEqual(pair.seen, ["/api/health"]);
  } finally {
    await pair.close();
  }
});
