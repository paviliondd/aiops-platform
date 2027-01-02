const test = require("node:test");
const assert = require("node:assert/strict");
const { load } = require("./load.cjs");
const { fromAws, invalidText, known } = load("connections.ts");
const { testText } = load("connections.ts", { document: { documentElement: { lang: "en" } } });
const from = { account_id: "111122223333", region: "ap-southeast-1", role_arn: "arn:aws:iam::111122223333:role/aiops-reader", external_id: "abcdefgh12345678", prefix: "tf" };
// The settings the server accepts. apps/api/tests/test_connections.py compares this list with the real one.
const FIELDS = {
  "aws_watch": ["account_id", "regions", "role_arn", "access_key_id", "secret_access_key", "external_id"],
  "aws_deploy": ["account_id", "region", "role_arn", "prefix", "access_key_id", "secret_access_key", "external_id"],
};
const fields = kind => FIELDS[kind].map(name => ({ name }));

test("the AWS steps fill only settings that the connection has", () => {
  assert.deepEqual(fromAws(fields("aws_watch"), from), { account_id: from.account_id, regions: from.region, role_arn: from.role_arn, external_id: from.external_id });
  assert.deepEqual(fromAws(fields("aws_deploy"), from), { account_id: from.account_id, region: from.region, role_arn: from.role_arn, external_id: from.external_id, prefix: "tf" });
});

test("a value from another kind is never sent", () => {
  assert.deepEqual(known([{ name: "url" }], { url: "https://x.example.com", prefix: "tf" }), { url: "https://x.example.com" });
});

test("a refused value says which one and what it has to look like", () => {
  assert.match(invalidText("URL", "https://hooks.example.com/x", "http://hooks.example.com/x"), /URL.*https:\/\//);
  assert.match(invalidText("Chat", "-1001234567890", "abc"), /Chat.*-1001234567890/);
  assert.match(invalidText("Model", "", "a b"), /Model/);
});

test("a failed test names the address, and Services that do exist", () => {
  const facts = { host: "loki.monitoring.svc", port: 3100, namespace: "monitoring", service: "loki" };
  assert.equal(testText({ at: "", code: "connection_service_missing", facts: { ...facts, near: ["loki.logging"] } }), "There is no Service loki in the namespace monitoring of this cluster. Services AIOps can see: loki.logging.");
  assert.match(testText({ at: "", code: "connection_port_missing", facts: { ...facts, ports: [80, 9095] } }), /3100\. It offers: 80, 9095\.$/);
  assert.equal(testText({ at: "", code: "connection_denied" }), "The service refused this key or password.");
});
