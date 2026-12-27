const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), ts = require("typescript");
const out = { exports: {} };
new Function("exports", "module", ts.transpileModule(fs.readFileSync(path.join(__dirname, "../lib/usage.ts"), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText)(out.exports, out);
const u = out.exports, MIN = 60000;

test("cores and bytes read naturally", () => {
  assert.deepEqual([0, 0.0042, 0.25, 1, 1.5].map(u.cores), ["0m", "4.2m", "250m", "1", "1.5"]);
  assert.deepEqual([1.5 * u.MIB, 128 * u.MIB, 1.5 * u.GIB].map(u.bytes), ["1.5 MiB", "128 MiB", "1.5 GiB"]);
});
test("the axis covers the peak with a round number", () => {
  for (const peak of [0.0003, 0.013, 0.95, 7, 63]) { const top = u.axisTop(peak, 0.001); assert.ok(top >= peak && top <= peak * 2.01, `${peak} ${top}`); }
  assert.equal(u.axisTop(0, 5), 5);
  assert.equal(u.axisTop(100 * u.MIB, u.MIB), 100 * u.MIB);
});
test("a pause in measuring breaks the line", () => {
  assert.deepEqual(u.runs([0, 5, 10, 60, 65].map(n => n * MIN), 5 * MIN), [[0, 1, 2], [3, 4]]);
  assert.deepEqual(u.runs([0, 30, 60].map(n => n * MIN), 5 * MIN), [[0, 1, 2]]); // merged steps are wider than one measurement
  assert.deepEqual(u.runs([], 1), []);
});
test("the pointer picks the closest point", () => assert.equal(u.nearest([0, 10, 20], 14), 1));
