// The door in front of the web app: HTTPS on one port and a secret first address, like a hosting panel.
// Whoever has not opened that address gets a plain 404 and never sees the sign-in page.
// Run by the chart next to server.js. Uses only Node, so the web image needs nothing else.
"use strict";
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const net = require("node:net");

const COOKIE = "aiops_entry";
const DAYS = 30;
// These carry their own credential and are called by machines that cannot keep a cookie.
const MACHINES = /^\/api\/integrations\/(webhook(\/[a-z0-9_-]+)?|alertmanager\/webhook|chatops\/decision)$/;
const HOP = new Set(["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host"]);
// Scripts, answers and pictures come from this address only, so text from a log or an alert that ever got to run as code could
// load nothing and send nothing elsewhere. The page itself needs inline scripts (Next.js) and the code editor needs a worker.
const POLICY = ["default-src 'self'", "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:", "font-src 'self' data:", "worker-src 'self' blob:",
  "connect-src 'self'", "object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'"].join("; ");
const LOCKED = `<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="robots" content="noindex"><title>404</title>
<style>body{font:16px/1.6 system-ui,sans-serif;max-width:34rem;margin:18vh auto;padding:0 1.25rem;color:#1d2733;background:#fff}@media(prefers-color-scheme:dark){body{color:#dfe6ee;background:#10161d}}</style>
<h1>404</h1><p>Hãy mở địa chỉ đầy đủ, gồm cả phần sau dấu gạch chéo. Người quản trị xem lại địa chỉ này trên máy chủ.</p><p lang="en">Open the full address, including the part after the slash. The administrator can look it up on the server.</p></html>`;

const same = (a, b) => {
  const one = crypto.createHash("sha256").update(a).digest(), two = crypto.createHash("sha256").update(b).digest();
  return crypto.timingSafeEqual(one, two);
};
/** The cookie proves the address was opened. A new address makes every old cookie worthless. */
const ticket = (entry) => crypto.createHmac("sha256", entry).update("aiops-entry-v1").digest("hex");

function cookie(header, name) {
  for (const part of (header ?? "").split(";")) {
    const at = part.indexOf("=");
    if (at > 0 && part.slice(0, at).trim() === name) return part.slice(at + 1).trim();
  }
  return "";
}

/** What to do with a request: forward (perhaps to a shorter path), enter (set the cookie, then go on) or refuse. */
function decide(entry, method, url, cookies) {
  const cut = url.search(/[?#]/), path = cut < 0 ? url : url.slice(0, cut), query = cut < 0 ? "" : url.slice(cut);
  if (path === "/healthz") return { action: "health" };
  if (!entry) return { action: "forward", url };
  const [, first = ""] = path.split("/", 2);
  if (first && same(first, entry)) {
    // One leading slash only: "//elsewhere" would send the browser to another site.
    const rest = "/" + path.slice(1 + first.length).replace(/^[/\\]+/, "");
    if (rest.startsWith("/api/")) return { action: "forward", url: rest + query };
    return { action: "enter", url: (rest === "/" ? "/now" : rest) + query };
  }
  if (MACHINES.test(path)) return { action: "forward", url };
  if (same(cookie(cookies, COOKIE), ticket(entry))) return { action: "forward", url };
  return { action: "refuse" };
}

function handler({ entry, upstream, secure }) {
  return (req, res) => {
    const plan = decide(entry, req.method, req.url ?? "/", req.headers.cookie);
    // The secret address must not travel to other sites as a referrer, nor be shown inside a foreign page.
    const guard = { "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Content-Security-Policy": POLICY };
    if (plan.action === "refuse") { res.writeHead(404, { ...guard, "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" }); return res.end(req.method === "HEAD" ? undefined : LOCKED); }
    if (plan.action === "enter") {
      res.writeHead(303, { ...guard, Location: plan.url, "Cache-Control": "no-store",
        "Set-Cookie": `${COOKIE}=${ticket(entry)}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; SameSite=Lax${secure ? "; Secure" : ""}` });
      return res.end();
    }
    const headers = {};
    for (const [name, value] of Object.entries(req.headers)) if (!HOP.has(name)) headers[name] = value;
    headers["x-forwarded-for"] = req.socket.remoteAddress ?? ""; headers["x-forwarded-proto"] = secure ? "https" : "http";
    const out = http.request({ host: upstream.hostname, port: upstream.port, method: req.method, path: plan.action === "health" ? "/runtime-config.js" : plan.url, headers }, (answer) => {
      if (plan.action === "health") { answer.resume(); res.writeHead(answer.statusCode === 200 ? 200 : 503, { "Cache-Control": "no-store" }); return res.end(answer.statusCode === 200 ? "ok\n" : "starting\n"); }
      const back = { ...guard };
      for (const [name, value] of Object.entries(answer.headers)) if (!HOP.has(name)) back[name] = value;
      res.writeHead(answer.statusCode ?? 502, back);
      answer.pipe(res);
      answer.on("error", () => res.destroy());
    });
    out.on("error", () => { if (res.headersSent) return res.destroy(); res.writeHead(plan.action === "health" ? 503 : 502, { ...guard, "Cache-Control": "no-store" }); res.end(); });
    res.on("close", () => out.destroy());
    if (plan.action === "health") out.end(); else req.pipe(out);
  };
}

/** HTTPS, and on the same port an answer to people who typed http://. */
function secureDoor({ entry, upstream, certificate }) {
  const tls = https.createServer({ ...certificate(), minVersion: "TLSv1.2" }, handler({ entry, upstream, secure: true }));
  const plain = http.createServer((req, res) => {
    const host = req.headers.host ?? "";
    if (!/^[A-Za-z0-9.:[\]-]+$/.test(host)) { res.writeHead(400); return res.end(); }
    res.writeHead(307, { Location: `https://${host}${req.url}`, "Cache-Control": "no-store", Connection: "close" }); res.end();
  });
  for (const server of [tls, plain]) server.on("clientError", (_, socket) => socket.destroy());
  const door = net.createServer((socket) => {
    socket.setTimeout(10_000, () => socket.destroy());
    socket.on("error", () => socket.destroy());
    socket.once("data", (first) => {
      socket.pause(); socket.setTimeout(0); socket.unshift(first);
      (first[0] === 22 ? tls : plain).emit("connection", socket); // 22 opens every TLS handshake
      process.nextTick(() => socket.resume());
    });
  });
  door.maxConnections = 2000;
  // A renewed certificate arrives in the mounted Secret; pick it up without a restart.
  setInterval(() => { try { tls.setSecureContext({ ...certificate(), minVersion: "TLSv1.2" }); } catch { /* keep the working one */ } }, 3_600_000).unref();
  return door;
}

function main(env = process.env) {
  const entry = (env.PANEL_ENTRY ?? "").trim();
  if (entry && !/^[A-Za-z0-9]{8,64}$/.test(entry)) throw new Error("PANEL_ENTRY must be 8 to 64 letters and digits");
  const upstream = new URL(env.PANEL_UPSTREAM ?? "http://127.0.0.1:3000"), folder = env.PANEL_TLS_DIR ?? "";
  const certificate = () => ({ cert: fs.readFileSync(`${folder}/tls.crt`), key: fs.readFileSync(`${folder}/tls.key`) });
  if (process.argv[2] === "fingerprint") { console.log(new crypto.X509Certificate(certificate().cert).fingerprint256); return; }
  const inner = http.createServer(handler({ entry, upstream, secure: false }));
  inner.on("clientError", (_, socket) => socket.destroy());
  const doors = [inner.listen(8080)];
  if (folder && fs.existsSync(`${folder}/tls.crt`)) doors.push(secureDoor({ entry, upstream, certificate }).listen(8443));
  process.on("SIGTERM", () => { for (const door of doors) door.close(); setTimeout(() => process.exit(0), 3000).unref(); });
}

module.exports = { decide, handler, secureDoor, ticket };
if (require.main === module) main();
