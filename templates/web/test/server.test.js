"use strict";

// Rauchtest für das Web-Grundgerüst: startet server.js auf einem freien Port
// und prüft die Startseite sowie unbekannte Pfade. Läuft ohne Installation.

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const test = require("node:test");

const root = path.resolve(__dirname, "..");
const TEST_TIMEOUT = 15000;

function startServer() {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ["server.js"], {
      cwd: root,
      env: { ...process.env, HOST: "127.0.0.1", PORT: "0" },
      stdio: ["ignore", "pipe", "pipe"]
    });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new Error(`Server startete nicht rechtzeitig.\n${stdout}${stderr}`));
    }, 10000);
    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      stdout += chunk;
      const match = stdout.match(/http:\/\/[^\s]+:(\d+)/);
      if (match) {
        clearTimeout(timer);
        resolve({ child, port: Number(match[1]) });
      }
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    child.once("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    child.once("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`Server beendete sich vorzeitig (Code ${code}).\n${stdout}${stderr}`));
    });
  });
}

async function stopServer(child) {
  if (child.exitCode !== null || child.signalCode !== null) {
    return;
  }
  const exited = once(child, "exit");
  child.kill("SIGTERM");
  await exited;
}

function requestStatus(port, requestPath, method = "GET") {
  return new Promise((resolve, reject) => {
    const request = http.request(
      { host: "127.0.0.1", port, method, path: requestPath },
      (response) => {
        response.resume();
        response.once("end", () => resolve(response.statusCode));
        response.once("error", reject);
      }
    );
    request.once("error", reject);
    request.end();
  });
}

test("Startseite wird ausgeliefert und unbekannte Pfade liefern 404", { timeout: TEST_TIMEOUT }, async () => {
  const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
  const title = index.match(/<title>([^<]+)<\/title>/);
  assert.ok(title, "index.html enthält einen <title>");

  const { child, port } = await startServer();
  try {
    const response = await fetch(`http://127.0.0.1:${port}/`);
    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type") || "", /text\/html/);
    const body = await response.text();
    assert.ok(body.includes(title[1]), "Antwort enthält den Seitentitel");

    const missing = await fetch(`http://127.0.0.1:${port}/gibt-es-nicht`);
    assert.equal(missing.status, 404);
    await missing.text();
  } finally {
    await stopServer(child);
  }
});

test("Nicht-GET-Anfragen werden mit 405 abgelehnt", { timeout: TEST_TIMEOUT }, async () => {
  const { child, port } = await startServer();
  try {
    const status = await requestStatus(port, "/", "POST");
    assert.equal(status, 405);
  } finally {
    await stopServer(child);
  }
});

test("Prozentkodierte Pfadwechsel werden mit 404 abgelehnt", { timeout: TEST_TIMEOUT }, async () => {
  const { child, port } = await startServer();
  try {
    const status = await requestStatus(port, "/%2e%2e/%2e%2e/etc/passwd");
    assert.equal(status, 404);
  } finally {
    await stopServer(child);
  }
});

test("Versteckte Dateien werden mit 404 abgelehnt", { timeout: TEST_TIMEOUT }, async () => {
  const { child, port } = await startServer();
  try {
    const status = await requestStatus(port, "/.vibe/project.env");
    assert.equal(status, 404);
  } finally {
    await stopServer(child);
  }
});
