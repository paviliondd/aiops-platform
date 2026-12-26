"use client";
import { useEffect, useRef, useState } from "react";
import { getJson } from "../lib/auth";
import { ago, t, when } from "../lib/i18n";

export type Cluster = { id: string; display_name: string; environment: string; namespaces: string[]; namespace_discovery?: boolean; reachable?: boolean; execution_configured: boolean };

export function useClusters() {
  const [clusters, setClusters] = useState<Cluster[]>([]), [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    getJson<{ items: Cluster[] }>("/api/clusters").then(r => { if (alive) setClusters(r.items); }).catch((e: Error) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, []);
  return { clusters, error };
}

/** Runs now and again every `seconds` while the page is visible. */
export function usePolling(run: () => void, seconds: number, key: string) {
  const latest = useRef(run);
  latest.current = run;
  useEffect(() => {
    latest.current();
    const timer = setInterval(() => { if (document.visibilityState === "visible") latest.current(); }, seconds * 1000);
    return () => clearInterval(timer);
  }, [seconds, key]);
}

export function Severity({ value }: { value: string }) {
  const critical = value === "critical" || value === "fatal" || value === "high";
  return <span className={critical ? "ops-critical" : "ops-warning"}><span aria-hidden="true">{critical ? "▲ " : "● "}</span>{t(`severity:${value}`)}</span>;
}

export function Status({ value }: { value: string }) {
  return <span className={`ui-status ui-status-${value}`}>{t(`status:${value}`)}</span>;
}

export function Ago({ at }: { at: string | null | undefined }) {
  return <time dateTime={at ?? undefined} title={when(at)}>{ago(at)}</time>;
}

export function ErrorNote({ text }: { text: string }) {
  return text ? <p className="ui-error" role="alert">{text}</p> : null;
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return <div className="ui-empty"><strong>{title}</strong>{children && <p>{children}</p>}</div>;
}

/** Hourly counts for one log pattern. One hue; each bar keeps a full-height hover target. */
export function Trend({ series, hours = 24 }: { series: { at: string; count: number }[]; hours?: number }) {
  const end = Math.floor(Date.now() / 3600000), byHour = new Map<number, number>();
  for (const point of series) {
    const hour = Math.floor(Date.parse(point.at) / 3600000);
    byHour.set(hour, (byHour.get(hour) ?? 0) + point.count);
  }
  const span = Math.min(hours, 48), group = Math.ceil(hours / span);
  const bars = Array.from({ length: span }, (_, i) => {
    const first = end - (span - i) * group + 1;
    let count = 0;
    for (let h = first; h < first + group; h++) count += byHour.get(h) ?? 0;
    return { at: new Date(first * 3600000).toISOString(), count };
  });
  const peak = Math.max(1, ...bars.map(b => b.count)), total = bars.reduce((sum, b) => sum + b.count, 0);
  return <div className="ui-trend" role="img" aria-label={t("{total} occurrences in the last {hours} hours, at most {peak} in one interval", { total, hours, peak })}>
    {bars.map(bar => <span key={bar.at} title={`${when(bar.at)}: ${bar.count}`}><i style={{ height: bar.count ? `${Math.max(8, bar.count / peak * 100)}%` : 0 }} /></span>)}
  </div>;
}

export function ScopeFilter({ clusters, cluster, namespace, onChange, disabled, required }: {
  clusters: Cluster[]; cluster: string; namespace: string; disabled?: boolean; required?: boolean; onChange: (cluster: string, namespace: string) => void;
}) {
  const names = [...new Set(clusters.filter(c => !cluster || c.id === cluster).flatMap(c => c.namespaces))].sort();
  return <>
    {(clusters.length > 1 || required) && <label>{t("Cluster")}<select value={cluster} disabled={disabled} onChange={e => onChange(e.target.value, "")}>
      <option value="">{required ? t("Select a cluster") : t("All clusters")}</option>
      {clusters.map(c => <option key={c.id} value={c.id}>{c.display_name} · {c.environment}</option>)}</select></label>}
    <label>{t("Namespace")}<select value={namespace} disabled={disabled} onChange={e => onChange(cluster, e.target.value)}>
      <option value="">{required ? t("Select a namespace") : t("All namespaces")}</option>
      {names.map(ns => <option key={ns}>{ns}</option>)}</select></label>
  </>;
}
