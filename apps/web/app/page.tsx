import AuthPanel from "./AuthPanel";

// Server component chay trong container web: phai goi API qua ten dich vu Docker (API_INTERNAL_URL),
// khong dung localhost (o trong container, localhost la chinh container web).
const API_URL =
  process.env.API_INTERNAL_URL ??
  process.env.AIOPS_PUBLIC_API_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  "http://localhost:8000";

type Ready = { status: string; checks: Record<string, boolean> } | null;

async function getReady(): Promise<Ready> {
  try {
    const res = await fetch(`${API_URL}/ready`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
    const value = await res.json();
    return value && typeof value.status === "string" && value.checks &&
      typeof value.checks === "object" && Object.values(value.checks).every(check => typeof check === "boolean")
      ? value : null;
  } catch {
    return null;
  }
}

export const dynamic = "force-dynamic";

export default async function Home() {
  const ready = await getReady();

  return (
    <main className="ops-workspace connection-page">
      <header className="ops-heading">
        <h1>Connections</h1>
      </header>
      {process.env.AIOPS_DEMO_MODE === "true" && <section className="ops-panel" aria-labelledby="demo-title">
        <h2 id="demo-title">Try a sample incident</h2>
        <p className="ops-copy">Sign in and follow a synthetic Kubernetes incident from detection through verification.</p>
        <a className="ops-button" href="/demo">Open sample incident</a>
      </section>}
      <div className="connection-grid">
        <div><AuthPanel /></div>
        <section className="ops-panel connection-health" aria-labelledby="health-title">
          <h2 id="health-title">Service health</h2>
          {ready === null ? <p className="ops-subtle" role="status">API unavailable. Service health could not be checked.</p> : <>
            <div className="connection-service"><span>API</span><span className={ready.status === "ready" ? "coverage-ok" : "coverage-missing"}>{ready.status}</span></div>
            {Object.entries(ready.checks).map(([name, ok]) => <div className="connection-service" key={name}><span>{name}</span><span className={ok ? "coverage-ok" : "coverage-missing"}>{ok ? "Ready" : "Needs attention"}</span></div>)}
          </>}
          <a className="ops-link connection-refresh" href="/">Refresh status</a>
        </section>
      </div>
    </main>
  );
}
