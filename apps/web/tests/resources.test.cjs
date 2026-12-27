const test = require("node:test");
const assert = require("node:assert/strict");
const { load } = require("./load.cjs");
const { amount, explain, percentOf, rate } = load("resources.ts");

test("small and missing traffic is never shown as zero by accident", () => {
  assert.equal(rate(null), "—"); assert.equal(rate(0), "0 B/s"); assert.equal(rate(700), "700 B/s"); assert.equal(rate(1536), "1.5 KiB/s"); assert.equal(rate(200000), "195 KiB/s"); assert.equal(rate(5 * 1048576), "5 MiB/s");
  assert.equal(percentOf(null, 4), null); assert.equal(percentOf(1, 0), null); assert.equal(percentOf(1, 4), 25);
});

test("a quota is written in the unit it counts", () => {
  assert.equal(amount("requests.cpu", 0.95), "950m"); assert.equal(amount("limits.memory", 2 ** 30), "1 GiB"); assert.equal(amount("requests.storage", 2 ** 30), "1 GiB"); assert.equal(amount("pods", 7), "7"); assert.equal(amount("count/secrets", 3), "3");
});

test("every finding has a sentence, and checks of other pages are left to them", () => {
  const facts = { used_percent: 89.4, days_left: 2.5, resource: "pods", phase: "Lost", condition: "DiskPressure" };
  for (const check of ["node_down", "node_pressure", "node_disk", "node_image_disk", "node_inodes", "node_memory", "node_cpu", "node_pids", "node_pods", "cluster_full", "node_loss", "volume", "volume_unbound", "quota", "job_failed"])
    assert.doesNotMatch(explain({ check, target: "x", facts }), /undefined|NaN|\{/, check);
  assert.match(explain({ check: "node_disk", target: "x", facts }), /89%.*2\.5/);
  assert.equal(explain({ check: "certificate", target: "x", facts }), null);
});
