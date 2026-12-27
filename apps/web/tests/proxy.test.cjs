const test = require("node:test");
const assert = require("node:assert/strict");
const { load } = require("./load.cjs");
const { forward, targetFor, safePath, MAX_BODY_BYTES } = load("proxy.ts");
const env = { AIOPS_API_INTERNAL_URL: "http://api:8000", AIOPS_EXECUTOR_INTERNAL_URL: "http://executor:8000" };

test("only requests that run or preview a change reach the executor", () => {
  assert.equal(targetFor("GET", "/api/incidents", env), env.AIOPS_API_INTERNAL_URL);
  assert.equal(targetFor("POST", "/api/clusters/local/proposals", env), env.AIOPS_EXECUTOR_INTERNAL_URL);
  assert.equal(targetFor("GET", "/api/executions/a", env), env.AIOPS_EXECUTOR_INTERNAL_URL);
  assert.equal(targetFor("GET", "/api/clusters/local/pods", env), env.AIOPS_API_INTERNAL_URL);
  assert.equal(targetFor("POST", "/api/executions/a", { AIOPS_API_INTERNAL_URL: "http://api:8000" }), "http://api:8000");
  assert.equal(targetFor("GET", "/api/me", {}), null);
});

test("paths that could leave /api are refused", () => {
  for (const path of ["/api/%2e%2e/metrics", "/api/..%2fmetrics", "/api//x", "/api/%5cx", "/metrics", "/api/%00", "/api/%zz"]) assert.equal(safePath(path), false, path);
  assert.equal(safePath("/api/incidents/0b1c?x=1".split("?")[0]), true);
});

test("alert sources keep their token and signature, and see the sign-in challenge", async () => {
  let seen;
  const send = async (url, options) => { seen = options.headers; return new Response("{}", { status: 401, headers: { "www-authenticate": "Basic" } }); };
  const response = await forward(new Request("https://site/api/integrations/webhook/sentry", { method: "POST", body: "{}", headers: { "x-aiops-token": "t", "sentry-hook-signature": "s", "x-real-ip": "1.1.1.1" } }), env, send);
  assert.deepEqual([seen.get("x-aiops-token"), seen.get("sentry-hook-signature"), seen.get("x-real-ip"), response.headers.get("www-authenticate")], ["t", "s", null, "Basic"]);
});

test("forwards the needed headers only and hides upstream ones", async () => {
  let seen;
  const send = async (url, options) => { seen = { url, options }; return new Response("{}", { status: 201, headers: { "content-type": "application/json", "set-cookie": "a=b", server: "x" } }); };
  const response = await forward(new Request("https://site/api/incidents?limit=2", { method: "POST", body: "{}", headers: { authorization: "Bearer t", cookie: "s=1", "x-forwarded-for": "1.1.1.1", "content-type": "application/json" } }), env, send);
  assert.equal(seen.url, "http://api:8000/api/incidents?limit=2");
  assert.equal(seen.options.headers.get("authorization"), "Bearer t");
  assert.equal(seen.options.headers.get("cookie"), null);
  assert.equal(seen.options.headers.get("x-forwarded-for"), null);
  assert.equal(response.status, 201);
  assert.equal(response.headers.get("set-cookie"), null);
});

test("large bodies, a missing API and a down API give clear errors", async () => {
  const never = async () => { throw new Error("must not be called"); };
  const large = new Request("https://site/api/x", { method: "POST", body: "x".repeat(MAX_BODY_BYTES + 1) });
  assert.equal((await forward(large, env, never)).status, 413);
  assert.equal((await forward(new Request("https://site/api/x"), {}, never)).status, 404);
  const down = await forward(new Request("https://site/api/x"), env, never);
  assert.equal(down.status, 502);
  assert.deepEqual(await down.json(), { detail: { code: "api_unreachable" } });
});
