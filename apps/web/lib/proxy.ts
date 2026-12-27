// Same-origin entry for the API. Only used when AIOPS_API_INTERNAL_URL is set.
const FORWARDED = [
  "authorization", "content-type", "accept",
  "x-alertmanager-secret", "x-chatops-timestamp", "x-chatops-signature", "x-aiops-token", "sentry-hook-signature",
];
const RETURNED = ["content-type", "www-authenticate", "content-disposition", "cache-control", "retry-after"];
export const MAX_BODY_BYTES = 2_000_000;

/** Requests that run or preview a change go to the service that holds write permission, when there is one. */
export function targetFor(method: string, path: string, env: Record<string, string | undefined>): string | null {
  const api = env.AIOPS_API_INTERNAL_URL;
  if (!api) return null;
  const executes = path.startsWith("/api/executions/")
    || (method === "POST" && (/^\/api\/clusters\/[^/]+\/proposals$/.test(path) || path.startsWith("/api/runbooks")));
  return (executes && env.AIOPS_EXECUTOR_INTERNAL_URL) || api;
}

export function safePath(path: string): boolean {
  let decoded: string;
  try { decoded = decodeURIComponent(path); } catch { return false; }
  return path.startsWith("/api/") && !/(^|\/)\.{1,2}(\/|$)|\\|\/\/|[\x00-\x1f]/.test(decoded);
}

function failure(status: number, code: string): Response {
  return Response.json({ detail: { code } }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function forward(request: Request, env: Record<string, string | undefined>, send: typeof fetch = fetch): Promise<Response> {
  const url = new URL(request.url);
  const base = targetFor(request.method, url.pathname, env);
  if (!base || !safePath(url.pathname)) return failure(404, "not_found");
  const headers = new Headers();
  for (const name of FORWARDED) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  let body: ArrayBuffer | undefined;
  if (request.method === "POST") {
    if (Number(request.headers.get("content-length") ?? 0) > MAX_BODY_BYTES) return failure(413, "request_too_large");
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) return failure(413, "request_too_large");
  }
  let upstream: Response;
  try {
    upstream = await send(base.replace(/\/+$/, "") + url.pathname + url.search, {
      method: request.method, headers, body, cache: "no-store", redirect: "manual",
      signal: AbortSignal.timeout(240_000), // an AI analysis may take several minutes
    });
  } catch {
    return failure(502, "api_unreachable");
  }
  const out = new Headers({ "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" });
  for (const name of RETURNED) {
    const value = upstream.headers.get(name);
    if (value !== null) out.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers: out });
}
