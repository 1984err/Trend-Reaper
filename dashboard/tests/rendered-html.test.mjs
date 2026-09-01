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
  assert.match(html, /<title>Trend Reaper — Extreme Turning-Point Research<\/title>/i);
  assert.match(html, /Market Status/i);
  assert.match(html, /Extreme Turning-Point Research/i);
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
  assert.doesNotMatch(dashboard, /LEARNED OUTLOOK|t\.outlook|DIRECTIONAL CALL/);
  assert.doesNotMatch(dashboard, /dangerouslySetInnerHTML|eval\s*\(/);
  assert.match(config, /host:\s*"127\.0\.0\.1"/);
});

test("research page exposes the corrected ranked-extreme contract and archive boundary", async () => {
  const research = await readFile(new URL("../app/research/ResearchLab.tsx", import.meta.url), "utf8");
  assert.match(research, /Extreme Turning-Point Research/);
  assert.match(research, /bottom-30 losers or top-30 winners/);
  assert.match(research, /Leaves the extreme|Reaches the opposite list|Relapses/);
  assert.match(research, /CURRENT EXTREME MEMBERSHIP|TURNING-POINT OUTCOMES/);
  assert.match(research, /Provider market-cap rank|Eligible ordinal|Eligible ordinal never breaks a tie/);
  assert.match(research, /INDEPENDENT MATURITY GATE|Enough different episodes and market periods/);
  assert.match(research, /20 unique confirmed episode clusters|six-hour market-block weighting/);
  assert.match(research, /CANDIDATE-TIME FEATURE READINESS|What was measurable before exit/);
  assert.match(research, /No outcome or post-exit columns|No venue-listing filter/);
  assert.match(research, /PRE-EXIT PATH READINESS|How measurements changed before/);
  assert.match(research, /Reason retained; never imputed|confirmed-versus-relapsed comparison remain off/);
  assert.match(research, /Old precursor scores|sign crossings are archived/i);
  assert.match(research, /READ-ONLY ARCHIVE/);
  assert.doesNotMatch(research, /PHASE 6 CONTROLLED DISCOVERY|PHASE 7 VALIDATION GATE/);
  assert.doesNotMatch(research, /OUTCOME MODEL VS BENCHMARKS|CONTROLLED PATTERN FUNNEL|assets appear to move before BTC/i);
});
