import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

async function render() {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}`);
  const { default: worker } = await import(workerUrl.href);

  return worker.fetch(
    new Request("http://127.0.0.1/", { headers: { accept: "text/html" } }),
    { ASSETS: { fetch: async () => new Response("Not found", { status: 404 }) } },
    { waitUntil() {}, passThroughOnException() {} },
  );
}

test("server-renders the Trend Reaper dashboard", async () => {
  const response = await render();
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);

  const html = await response.text();
  assert.match(html, /<title>Trend Reaper — Crypto Edge Research<\/title>/i);
  assert.match(html, /Matched markets/i);
  assert.match(html, /Paper positions/i);
  assert.doesNotMatch(html, /COINGECKO_API_KEY|CG-[A-Za-z0-9]{16,}/i);
});

test("page delegates to the reviewed dashboard component", async () => {
  const [page, dashboard, config] = await Promise.all([
    readFile(new URL("../app/page.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/Dashboard.tsx", import.meta.url), "utf8"),
    readFile(new URL("../vite.config.ts", import.meta.url), "utf8"),
  ]);

  assert.match(page, /import Dashboard from "\.\/Dashboard"/);
  assert.match(page, /<Dashboard\s*\/>/);
  assert.match(dashboard, /fetch\(`\/data\/dashboard\.json\?t=/);
  assert.doesNotMatch(dashboard, /dangerouslySetInnerHTML|eval\s*\(/);
  assert.match(config, /host:\s*"127\.0\.0\.1"/);
});
