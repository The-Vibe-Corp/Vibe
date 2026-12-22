"use strict";

// Minimaler statischer Server ohne Abhängigkeiten (Node.js 22).
// Aufruf: node server.js   (PORT und HOST per Umgebung überschreibbar)

const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const root = fs.realpathSync(__dirname);
const host = process.env.HOST || "127.0.0.1";
const requestedPort = process.env.PORT ? Number(process.env.PORT) : 8080;
const port = Number.isInteger(requestedPort) && requestedPort >= 0 && requestedPort <= 65535
  ? requestedPort
  : 8080;

const CONTENT_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".gif": "image/gif",
  ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon",
  ".jpeg": "image/jpeg",
  ".jpg": "image/jpeg",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".map": "application/json; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".wasm": "application/wasm",
  ".webp": "image/webp",
  ".woff": "font/woff",
  ".woff2": "font/woff2"
};

function sendText(res, status, text) {
  res.writeHead(status, {
    "Content-Type": "text/plain; charset=utf-8",
    "Content-Length": Buffer.byteLength(text),
    "Cache-Control": "no-store"
  });
  res.end(text);
}

// Liefert den Dateipfad innerhalb des Projektordners oder null, wenn der
// angefragte Pfad ungültig ist, das Projekt verlassen würde oder auf eine
// versteckte Datei zeigt.
function resolveRequestPath(urlPath) {
  const rawPath = String(urlPath || "/").split("?")[0];
  let decoded;
  try {
    decoded = decodeURIComponent(rawPath);
  } catch {
    return null;
  }
  if (decoded.includes("\0") || decoded.includes("\\")) {
    return null;
  }
  const relative = decoded.replace(/^\/+/, "");
  const segments = relative.split("/").filter(Boolean);
  if (segments.some((segment) => segment === ".." || segment.startsWith("."))) {
    return null;
  }
  const candidate = path.resolve(root, relative);
  if (candidate !== root && !candidate.startsWith(root + path.sep)) {
    return null;
  }
  return candidate;
}

async function serveFile(req, res, filePath) {
  let realPath;
  let stats;
  try {
    realPath = await fs.promises.realpath(filePath);
    stats = await fs.promises.stat(realPath);
  } catch {
    sendText(res, 404, "Nicht gefunden");
    return;
  }
  if (realPath !== root && !realPath.startsWith(root + path.sep)) {
    // Symlinks dürfen nicht aus dem Projekt herausführen.
    sendText(res, 404, "Nicht gefunden");
    return;
  }
  if (!stats.isFile()) {
    sendText(res, 404, "Nicht gefunden");
    return;
  }
  res.writeHead(200, {
    "Content-Type": CONTENT_TYPES[path.extname(realPath).toLowerCase()]
      || "application/octet-stream",
    "Content-Length": stats.size,
    "Cache-Control": "no-store"
  });
  if (req.method === "HEAD") {
    res.end();
    return;
  }
  const stream = fs.createReadStream(realPath);
  stream.on("error", () => {
    res.destroy();
  });
  stream.pipe(res);
}

async function handleRequest(req, res) {
  if (req.method !== "GET" && req.method !== "HEAD") {
    res.writeHead(405, { "Allow": "GET, HEAD", "Content-Type": "text/plain; charset=utf-8" });
    res.end("Methode nicht erlaubt");
    return;
  }
  let filePath = resolveRequestPath(req.url);
  if (!filePath) {
    sendText(res, 404, "Nicht gefunden");
    return;
  }
  if (filePath === root) {
    filePath = path.join(root, "index.html");
  }
  let stats;
  try {
    stats = await fs.promises.stat(filePath);
  } catch {
    sendText(res, 404, "Nicht gefunden");
    return;
  }
  if (stats.isDirectory()) {
    filePath = path.join(filePath, "index.html");
  }
  await serveFile(req, res, filePath);
}

const server = http.createServer((req, res) => {
  handleRequest(req, res).catch((error) => {
    console.error("Anfrage fehlgeschlagen:", error);
    if (!res.headersSent) {
      sendText(res, 500, "Interner Serverfehler");
    } else {
      res.destroy();
    }
  });
});

server.on("error", (error) => {
  console.error("Serverfehler:", error.message);
  process.exitCode = 1;
});

server.listen(port, host, () => {
  const address = server.address();
  const shownHost = host === "0.0.0.0" ? "localhost" : host;
  const urlHost = shownHost.includes(":") ? `[${shownHost}]` : shownHost;
  console.log(`Server läuft unter http://${urlHost}:${address.port}`);
});

function shutdown(signal) {
  console.log(`${signal} empfangen, Server wird beendet.`);
  server.close(() => process.exit(0));
  if (typeof server.closeAllConnections === "function") {
    server.closeAllConnections();
  }
  setTimeout(() => process.exit(0), 5000).unref();
}

process.on("SIGINT", () => shutdown("SIGINT"));
process.on("SIGTERM", () => shutdown("SIGTERM"));
