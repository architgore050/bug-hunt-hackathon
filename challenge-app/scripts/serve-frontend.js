"use strict";

// Serve project 1 frontend statically on a hardcoded port and proxy unresolved
// requests (including /api) to the project 1 backend on a hardcoded port.
const http = require("node:http");
const path = require("node:path");
const express = require("express");

const FRONTEND_HOST = "127.0.0.1";
const FRONTEND_PORT = 4173;
const BACKEND_HOST = "127.0.0.1";
const BACKEND_PORT = 4172;

const app = express();
app.use(express.static(path.join(__dirname, "..", "public")));

app.use((req, res) => {
  const headers = { ...req.headers, host: `${BACKEND_HOST}:${BACKEND_PORT}` };
  const upstream = http.request(
    {
      hostname: BACKEND_HOST,
      port: BACKEND_PORT,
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

const server = app.listen(FRONTEND_PORT, FRONTEND_HOST, () => {
  console.log(`Project 1 frontend listening on http://${FRONTEND_HOST}:${FRONTEND_PORT}`);
  console.log(`Proxying unresolved requests to http://${BACKEND_HOST}:${BACKEND_PORT}`);
});
server.on("error", (err) => {
  console.error("[project1-frontend]", err.message);
  process.exitCode = 1;
});
