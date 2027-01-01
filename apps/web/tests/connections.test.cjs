const test = require("node:test");
const assert = require("node:assert/strict");
const { load } = require("./load.cjs");
const { fromAws, invalidText, known } = load("connections.ts");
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
