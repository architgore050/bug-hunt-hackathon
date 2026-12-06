"use strict";

// Serve project 1 frontend statically on a hardcoded port and proxy unresolved
// requests (including /api) to the project 1 backend on a hardcoded port.
//
// The four HTML shells are deliberately NOT served from public/ here: the
// backend replaces __ASSET_VERSION__ in them before sending, and serving the
// raw files would leak the placeholder and defeat cache busting. They fall
// through to the proxy so there is exactly one stamping implementation
// (server.js), mirroring the nginx deployment of Option B.
const http = require("node:http");
const path = require("node:path");
const express = require("express");

const FRONTEND_HOST = "127.0.0.1";
const FRONTEND_PORT = 4173;
const BACKEND_HOST = "127.0.0.1";
const BACKEND_PORT = 4172;
const SHELL_PATHS = new Set(["/", "/index.html", "/admin", "/admin.html"]);

function createApp({
  publicDir = path.join(__dirname, "..", "public"),
  backendHost = BACKEND_HOST,
  backendPort = BACKEND_PORT,
} = {}) {
  const app = express();
  const staticFiles = express.static(publicDir, { index: false });

  app.use((req, res, next) => {
    if ((req.method === "GET" || req.method === "HEAD") && SHELL_PATHS.has(req.path)) {
      return next();
    }
    return staticFiles(req, res, next);
  });

  app.use((req, res) => {
    const headers = { ...req.headers, host: `${backendHost}:${backendPort}` };
    const upstream = http.request(
      {
        hostname: backendHost,
        port: backendPort,
        path: req.url,
        method: req.method,
        headers,
      },
      (upstreamRes) => {
        res.statusCode = upstreamRes.statusCode || 502;
        for (const [name, value] of Object.entries(upstreamRes.headers)) {
          if (value !== undefined) res.setHeader(name, value);
        }
        upstreamRes.pipe(res);
      }
    );
    upstream.on("error", () => {
      if (!res.headersSent) res.statusCode = 502;
      res.end("Bad Gateway");
    });
    req.pipe(upstream);
  });
  return app;
}

function start() {
  const server = createApp().listen(FRONTEND_PORT, FRONTEND_HOST, () => {
    console.log(`Project 1 frontend listening on http://${FRONTEND_HOST}:${FRONTEND_PORT}`);
    console.log(`Proxying unresolved requests to http://${BACKEND_HOST}:${BACKEND_PORT}`);
  });
  server.on("error", (err) => {
    console.error("[project1-frontend]", err.message);
    process.exitCode = 1;
  });
  return server;
}

if (require.main === module) {
  start();
}

module.exports = { createApp, start, SHELL_PATHS, FRONTEND_PORT, BACKEND_PORT };
