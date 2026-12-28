"use client";
import { useEffect, useState } from "react";
import { getJson } from "../../lib/auth";
import { pick, t, type Localized } from "../../lib/i18n";
import Gate from "../Gate";
import { Empty, ErrorNote, ScopeFilter, Severity, runningServices, useClusters } from "../shared";
import { startScope } from "../../lib/scope-link";

type Finding = { check: string; severity: "high" | "medium" | "low"; container: string | null; title: Localized; fix: Localized };
type Scan = { workloads: number; coverage: Record<string, string>; counts: Record<string, number>; items: { kind: string; name: string; findings: Finding[] }[] };

function Posture() {
  const { clusters, error: clusterError } = useClusters();
  const [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState(""), [scan, setScan] = useState<Scan | null>(null), [error, setError] = useState("");
  useEffect(() => {
    if (!clusters.length) return;
    let alive = true;
    void runningServices().then(services => { if (alive) { const start = startScope(clusters, services); setCluster(start.cluster); setNamespace(start.namespace); } });
    return () => { alive = false; };
  }, [clusters]);
  useEffect(() => {
    setScan(null); setError("");
    if (!cluster || !namespace) return;
    let alive = true;
    getJson<Scan>(`/api/clusters/${encodeURIComponent(cluster)}/posture?${new URLSearchParams({ namespace })}`)
      .then(r => { if (alive) setScan(r); }).catch((e: Error) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [cluster, namespace]);
  const missing = Object.entries(scan?.coverage ?? {}).filter(([, state]) => state !== "available");
  return <>
    <header className="ops-heading"><div><h1>{t("Configuration check")}</h1><p>{t("Finds missing limits, probes and risky privileges before they become incidents. Read-only.")}</p></div></header>
    <div className="ui-filters"><ScopeFilter required clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => { setCluster(c); setNamespace(n); }} /></div>
    <ErrorNote text={error || clusterError} />
    {!namespace ? <section className="ops-panel"><Empty title={t("Select a namespace to check.")} /></section> : !scan ? !error && <p role="status">{t("Checking…")}</p> : <>
      {missing.length > 0 && <p className="ops-callout">{t("Could not read: {list}", { list: missing.map(([kind]) => kind).join(", ") })}</p>}
      <p>{t("{n} workloads", { n: scan.workloads })}, {(["high", "medium", "low"] as const).map(level => `${scan.counts[level]} ${t(`severity:${level}`).toLowerCase()}`).join(", ")}</p>
      {scan.items.map(item => <details key={item.kind + item.name} className="ops-panel" open={item.findings.some(f => f.severity === "high") || undefined}>
        <summary><strong>{item.name}</strong> <small>{item.kind}, {item.findings.length ? t("{n} findings", { n: item.findings.length }) : `✓ ${t("no findings")}`}</small></summary>
        <ul className="ui-findings">{item.findings.map((f, i) => <li key={i}><Severity value={f.severity} /><div><b>{pick(f.title)}</b>{f.container && <small>, {f.container}</small>}<p>{pick(f.fix)}</p></div></li>)}</ul>
      </details>)}
      {!scan.items.length && <section className="ops-panel"><Empty title={t("This namespace has no workloads.")} /></section>}
    </>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Posture />}</Gate></main>; }
