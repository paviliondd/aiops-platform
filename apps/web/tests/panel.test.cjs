const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { decide, handler, secureDoor, ticket } = require("../panel.cjs");

const ENTRY = "k3Jq9ZtYw2Lm", opened = `x=1; aiops_entry=${ticket(ENTRY)}`;

test("only the secret address opens the door", () => {
  for (const url of ["/", "/now", "/login", "/api/auth/login", "/runtime-config.js", "/_next/static/a.js", `/${ENTRY}x`, `/${ENTRY.toLowerCase()}`, "/api/integrations/channels", "/api/integrations/webhook/../../users"])
    assert.equal(decide(ENTRY, "GET", url, "").action, "refuse", url);
  assert.deepEqual(decide(ENTRY, "GET", `/${ENTRY}`, ""), { action: "enter", url: "/now" });
  assert.deepEqual(decide(ENTRY, "GET", `/${ENTRY}/incidents?x=1`, ""), { action: "enter", url: "/incidents?x=1" });
  assert.deepEqual(decide(ENTRY, "GET", "/now", opened), { action: "forward", url: "/now" });
  assert.equal(decide(ENTRY, "GET", "/now", "aiops_entry=" + ticket("another-entry")).action, "refuse");
});

test("the door never sends a browser to another site", () => {
  for (const tail of ["//evil.example", "/\\evil.example", "///evil.example/x", "/\\/evil.example"]) {
    const { action, url } = decide(ENTRY, "GET", `/${ENTRY}${tail}`, "");
    assert.equal(action, "enter"); assert.equal(new URL(url, "https://panel.test").host, "panel.test", tail);
  }
});

test("machines that send alerts need no cookie, with or without the secret part", () => {
  for (const url of ["/api/integrations/webhook/grafana", "/api/integrations/alertmanager/webhook", "/api/integrations/chatops/decision"]) {
    assert.deepEqual(decide(ENTRY, "POST", url, ""), { action: "forward", url });
    assert.deepEqual(decide(ENTRY, "POST", `/${ENTRY}${url}`, ""), { action: "forward", url });
  }
});

test("without a secret address everything passes, as behind a company sign-on", () => {
  assert.deepEqual(decide("", "GET", "/now?a=1", ""), { action: "forward", url: "/now?a=1" });
});

const listen = (server) => new Promise((done) => server.listen(0, "127.0.0.1", () => done(server.address().port)));
const ask = (lib, options, body) => new Promise((done, fail) => {
  const req = lib.request({ host: "127.0.0.1", rejectUnauthorized: false, agent: false, ...options }, (res) => { let text = ""; res.on("data", (d) => { text += d; }); res.on("end", () => done({ status: res.statusCode, headers: res.headers, text })); });
  req.on("error", fail); req.end(body);
});

test("one port speaks HTTPS, sends http:// visitors to https:// and forwards requests whole", async (t) => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "panel-"));
  try { execFileSync("openssl", ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", `${folder}/k`, "-out", `${folder}/c`, "-days", "2", "-subj", "/CN=t"], { stdio: "ignore" }); }
  catch { return t.skip("openssl is not here"); }
  const app = http.createServer((req, res) => { let body = ""; req.on("data", (d) => { body += d; }); req.on("end", () => { res.setHeader("X-Seen", req.headers["x-forwarded-proto"]); res.end(`${req.method} ${req.url} ${body}`); }); });
  const upstream = new URL(`http://127.0.0.1:${await listen(app)}`);
  const door = secureDoor({ entry: ENTRY, upstream, certificate: () => ({ cert: fs.readFileSync(`${folder}/c`), key: fs.readFileSync(`${folder}/k`) }) }), port = await listen(door);
  try {
    const typed = await ask(http, { port, path: `/${ENTRY}`, headers: { host: "10.0.0.5:30443" } });
    assert.equal(typed.status, 307); assert.equal(typed.headers.location, `https://10.0.0.5:30443/${ENTRY}`);
    const stranger = await ask(https, { port, path: "/now" });
    assert.equal(stranger.status, 404); assert.doesNotMatch(stranger.text, /aiops/i);
    const entered = await ask(https, { port, path: `/${ENTRY}` }), set = entered.headers["set-cookie"][0];
    assert.equal(entered.headers.location, "/now"); assert.match(set, /HttpOnly; SameSite=Lax; Secure$/); assert.doesNotMatch(set, new RegExp(ENTRY));
    const inside = await ask(https, { port, method: "POST", path: "/api/x?y=1", headers: { cookie: set.split(";")[0], "x-forwarded-proto": "http" } }, "hello");
    assert.equal(inside.text, "POST /api/x?y=1 hello"); assert.equal(inside.headers["x-seen"], "https"); assert.equal(inside.headers["x-frame-options"], "DENY");
    for (const answer of [stranger, inside]) { assert.match(answer.headers["content-security-policy"], /connect-src 'self'; object-src 'none'/); assert.doesNotMatch(answer.headers["content-security-policy"], /unsafe-eval|https?:|\*/); }
    app.close(); app.closeAllConnections();
    assert.equal((await ask(https, { port, path: "/healthz" })).status, 503);
  } finally { door.close(); app.close(); app.closeAllConnections(); fs.rmSync(folder, { recursive: true }); }
});

test("behind an Ingress the plain door sets a cookie that also works without TLS", async () => {
  const door = http.createServer(handler({ entry: ENTRY, upstream: new URL("http://127.0.0.1:9"), secure: false })), port = await listen(door);
  try { assert.doesNotMatch((await ask(http, { port, path: `/${ENTRY}` })).headers["set-cookie"][0], /Secure/); assert.equal((await ask(http, { port, path: "/now", headers: { cookie: opened } })).status, 502); }
  finally { door.close(); }
});
