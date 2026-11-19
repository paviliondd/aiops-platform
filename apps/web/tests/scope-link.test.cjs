const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

const source = fs.readFileSync(path.join(__dirname, "../lib/scope-link.ts"), "utf8");
const target = { exports: {} };
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } });
new Function("exports", outputText)(target.exports);
const { explorerHref, visibleExplorerScope, incidentHref, incidentTarget } = target.exports;

const clusters = [
  { id: "east", namespaces: ["shop", "tools"] },
  { id: "west", namespaces: ["shop"] },
];

test("workload link preserves cluster even when namespace names are identical", () => {
  const href = explorerHref({ cluster: "west", namespace: "shop" }, "workload-uid");
  assert.deepEqual(visibleExplorerScope(href.split("?")[1], clusters), {
    cluster: "west", namespace: "shop", uid: "workload-uid",
  });
});

test("explorer scope link loads inventory without selecting a workload", () => {
  assert.deepEqual(visibleExplorerScope("cluster=east&namespace=tools", clusters), {
    cluster: "east", namespace: "tools", uid: null,
  });
});

test("unknown, incomplete and inaccessible scopes never fall back to another scope", () => {
  for (const search of ["cluster=west&namespace=tools", "cluster=west", "cluster=unknown&namespace=shop"]) {
    assert.equal(visibleExplorerScope(search, clusters), null);
  }
});

const incidentId = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
const incidentScope = { cluster: "west", namespace: "shop" };

test("incident link preserves exact scope and incident ID", () => {
  const url = new URL(incidentHref(incidentScope, incidentId), "http://localhost");
  assert.deepEqual(incidentTarget(url.search, url.hash, clusters), {
    scope: incidentScope, id: incidentId,
  });
});

test("legacy incident fragments still resolve without scope parameters", () => {
  assert.deepEqual(incidentTarget("", `#${incidentId}`, clusters), {
    scope: null, id: incidentId,
  });
});

test("incident links reject a malformed ID or an inaccessible scope", () => {
  assert.throws(() => incidentTarget("", "#not-an-id", clusters), /invalid ID/);
  assert.throws(() => incidentTarget("cluster=west&namespace=tools", `#${incidentId}`, clusters), /unavailable/);
});
