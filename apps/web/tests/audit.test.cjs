const test = require("node:test");
const assert = require("node:assert/strict");
const { load } = require("./load.cjs");

const { actionText, targetLink, targetText } = load("audit.ts", { document: { documentElement: { lang: "en" } } });
const ID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301";

test("actions read as sentences, and an unknown one keeps its name", () => {
  assert.equal(actionText("approval.approved"), "Approved a request");
  assert.equal(actionText("grafana.webhook_received"), "Received alerts from another system");
  assert.equal(actionText("something.new"), "something.new");
});

test("targets are named when the API knows them", () => {
  const incident = { kind: "incident", id: ID, name: "web", namespace: "shop" };
  assert.equal(targetText(ID, incident), "web (shop)");
  assert.equal(targetLink(incident), `/incidents?incident=${ID}`);
  assert.equal(targetText(ID, { kind: "approval", id: ID, actions: [{ type: "scale", kind: "Deployment", namespace: "shop", name: "web", replicas: 3 }] }), "Set web to 3 replicas (shop)");
  assert.equal(targetText(ID, { kind: "approval", id: ID, route: "infra_apply", stack: "orders", actions: [] }), "Change AWS resources: orders");
  assert.equal(targetText("lan", undefined, "Lan Nguyen"), "Lan Nguyen (lan)");
});

test("an id nobody could name is shortened, other targets stay as they are", () => {
  assert.equal(targetText(ID), "3f2504e0…");
  assert.equal(targetText("slack"), "slack");
  assert.equal(targetText("GET /api/audit"), "GET /api/audit");
  assert.equal(targetLink(undefined), null);
});
