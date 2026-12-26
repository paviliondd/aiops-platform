export const dynamic = "force-dynamic";

/** Readiness of the API and its dependencies, for the sign-in page. Booleans only. */
export async function GET() {
  const base = process.env.AIOPS_API_INTERNAL_URL ?? process.env.API_INTERNAL_URL ??
    process.env.AIOPS_PUBLIC_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  const headers = { "Cache-Control": "no-store" };
  try {
    const response = await fetch(`${base.replace(/\/+$/, "")}/ready`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
    const value = await response.json();
    const checks = Object.fromEntries(Object.entries(value.checks ?? {}).filter(([, ok]) => typeof ok === "boolean"));
    return Response.json({ api: true, ready: value.status === "ready", checks }, { headers });
  } catch {
    return Response.json({ api: false, ready: false, checks: {} }, { headers });
  }
}
