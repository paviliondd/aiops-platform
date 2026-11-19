const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

const source = fs.readFileSync(path.join(__dirname, "../lib/incident-rca.ts"), "utf8");
const target = { exports: {} };
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } });
new Function("exports", outputText)(target.exports);
const { rcaSummary, evidenceGaps } = target.exports;

test("validated RCA retains cause, explanation, score and change count", () => {
  assert.deepEqual(rcaSummary({
    root_cause: "Startup failed", explanation: "The container exited.", confidence: 0.84, actions: [],
  }), {
    cause: "Startup failed", explanation: "The container exited.", confidence: 84, actionCount: 0,
  });
});

test("old and malformed results display only fields that are usable", () => {
  assert.deepEqual(rcaSummary({ root_cause: "Prior analysis", confidence: "0.8" }), {
    cause: "Prior analysis", explanation: null, confidence: null, actionCount: null,
  });
  for (const value of [null, [], "legacy JSON text", { confidence: 1.7 }, { root_cause: "  " }]) {
    assert.equal(rcaSummary(value), null);
  }
  assert.equal(rcaSummary({ root_cause: "Low confidence", confidence: 0 }).confidence, 0);
});

test("evidence gaps reflect explicit snapshot data only", () => {
  assert.deepEqual(evidenceGaps({
    metrics: { status: "unavailable", reason: "metrics_not_configured" },
    logs_unavailable: ["worker:previous", "", 42],
  }), ["Prometheus metrics were not configured.", "Logs unavailable: worker:previous."]);
  assert.deepEqual(evidenceGaps({
    metrics: { status: "unavailable", reason: "metrics_query_failed" },
  }), ["Prometheus metrics were unavailable for this snapshot."]);
  assert.deepEqual(evidenceGaps({ metrics: { status: "available" }, logs_unavailable: [] }), []);
  assert.deepEqual(evidenceGaps({}), []);
});
