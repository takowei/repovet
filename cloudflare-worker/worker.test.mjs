// Run: node cloudflare-worker/worker.test.mjs  (no framework needed)
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { copyFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "worker-"));
copyFileSync(join(dirname(fileURLToPath(import.meta.url)), "worker.js"), join(dir, "worker.mjs"));
const worker = (await import(pathToFileURL(join(dir, "worker.mjs")).href)).default;

const SECRET = "s3cret";
const sign = (bytes) => "sha256=" + createHmac("sha256", SECRET).update(bytes).digest("hex");
const call = (body, sig, env = { GITHUB_WEBHOOK_SECRET: SECRET }) =>
  worker.fetch(
    new Request("https://x.test/", {
      method: "POST",
      body,
      headers: { "X-GitHub-Event": "ping", ...(sig ? { "X-Hub-Signature-256": sig } : {}) },
    }),
    env,
  );

const ascii = Buffer.from('{"a":1}');
assert.equal((await call(ascii, sign(ascii))).status, 200, "valid signature accepted");
assert.equal((await call(ascii, "sha256=" + "0".repeat(64))).status, 401, "bad signature rejected");
assert.equal((await call(ascii, null)).status, 401, "missing signature rejected");

const bom = Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), ascii]);
assert.equal((await call(bom, sign(bom))).status, 200, "BOM body verified over raw bytes");
const invalid = Buffer.from([0x7b, 0xff, 0xfe, 0x7d]);
assert.equal((await call(invalid, sign(invalid))).status, 200, "invalid UTF-8 body verified over raw bytes");

assert.equal((await call(ascii, sign(ascii), {})).status, 500, "no secret -> fail closed");
assert.equal((await call(ascii, sign(ascii), { GITHUB_WEBHOOK_SECRET: "" })).status, 500, "empty secret -> fail closed");
console.log("worker.test.mjs: all assertions passed");
