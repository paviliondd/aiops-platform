"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { getJson } from "../lib/auth";
import { ago, t, when } from "../lib/i18n";

export type Cluster = { id: string; display_name: string; environment: string; namespaces: string[]; namespace_discovery?: boolean; reachable?: boolean; execution_configured: boolean };

/** Services, worst first. A page still opens when this list cannot be read. */
export const runningServices = () => getJson<{ items: { cluster_id: string; namespace: string; kind: string; name: string }[] }>("/api/services").then(r => r.items, () => []);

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

/** Reads a path now and every `seconds`. An empty path reads nothing. */
export function useLoad<T>(path: string, seconds = 60) {
  const [state, setState] = useState<{ path: string; data: T | null; error: string }>({ path, data: null, error: "" });
  const current = useRef(path);
  current.current = path;
  const reload = useCallback(async () => {
    const asked = current.current;
    if (!asked) return;
    try {
      const data = await getJson<T>(asked);
      if (current.current === asked) setState({ path: asked, data, error: "" });
    } catch (e) {
      // Keep the last data for the same question; never show another question's data.
      if (current.current === asked) setState(s => ({ path: asked, data: s.path === asked ? s.data : null, error: e instanceof Error ? e.message : String(e) }));
    }
  }, []);
  usePolling(() => { void reload(); }, seconds, path);
  return { data: state.path === path ? state.data : null, error: state.path === path ? state.error : "", reload };
}

/** One action at a time, with its error text. */
export function useRun() {
  const [busy, setBusy] = useState(""), [error, setError] = useState("");
  const run = async (name: string, task: () => Promise<unknown>) => {
    setBusy(name); setError("");
    let done = true;
    try { await task(); } catch (e) { done = false; setError(e instanceof Error ? e.message : String(e)); }
    setBusy("");
    return done;
  };
  return { busy, error, run };
}

const STATE_ICON: Record<string, string> = { degraded: "▲", critical: "▲", burning: "▲", exhausted: "▲", risk: "▲", warning: "●", oversized: "●", unset: "●", normal: "✓", healthy: "✓", fits: "✓", unknown: "?", collecting: "…" };
export function State({ value }: { value: string }) {
  return <span className={`ui-state ui-state-${value}`}><span aria-hidden="true">{STATE_ICON[value] ?? "●"}</span> {t(`state:${value}`)}</span>;
}

export type Change = { id: string; at: string; cluster_id: string; namespace: string; workload: string; change: string; by: string | null; automatic?: boolean | null; minutes_before?: number;
  details: { field: string; container: string | null; before: unknown; after: unknown }[] };

function short(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return Object.entries(value).map(([k, v]) => `${k} ${v && typeof v === "object" ? Object.entries(v).map(([a, b]) => `${a}=${b}`).join(" ") : v}`).join(", ") || "—";
  return String(value);
}
/** Images usually differ only in the tag, so the shared part is dropped. */
export function changeText(c: Change): string {
  const d = c.details[0];
  if (!d) return t(`change:${c.change}`);
  if (c.change === "aws") return short(d.after);
  const [before, after] = [short(d.before), short(d.after)], cut = d.field === "image" && before.split(":")[0] === after.split(":")[0] ? before.lastIndexOf(":") : -1;
  return `${t(`change:${c.change}`)}: ${before} → ${cut > 0 ? after.slice(after.lastIndexOf(":")) : after}`;
}
export function ChangeRow({ change: c, lead, children }: { change: Change; lead?: string; children?: React.ReactNode }) {
  return <li className="ui-change"><small>{lead ?? <Ago at={c.at} />}</small><div><b>{c.workload.split("/")[1]}</b> <small>{c.workload.split("/")[0]}, {c.namespace}</small>
    <p>{changeText(c)}{c.by && <small>, {c.by}</small>}{c.automatic && <small>, {t("by the autoscaler")}</small>}{c.automatic === null && <small>, {t("perhaps by the autoscaler, which could not be read")}</small>}</p>{children}</div></li>;
}

/** Problems of nodes belong to no namespace. */
export const place = (namespace: string) => namespace === "(cluster)" ? t("the whole cluster") : namespace;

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

export function ScopeFilter({ clusters, cluster, namespace, onChange, disabled, required, external }: {
  clusters: Cluster[]; cluster: string; namespace: string; disabled?: boolean; required?: boolean; external?: boolean; onChange: (cluster: string, namespace: string) => void;
}) {
  const names = [...new Set(clusters.filter(c => !cluster || c.id === cluster).flatMap(c => c.namespaces))].sort();
  return <>
    {(clusters.length > 1 || required || external) && <label>{t("Cluster")}<select value={cluster} disabled={disabled} onChange={e => onChange(e.target.value, "")}>
      <option value="">{required ? t("Select a cluster") : t("All clusters")}</option>
      {clusters.map(c => <option key={c.id} value={c.id}>{c.display_name}, {c.environment}</option>)}{external && <option value="external">{t("Other systems")}</option>}</select></label>}
    <label>{t("Namespace")}<select value={namespace} disabled={disabled} onChange={e => onChange(cluster, e.target.value)}>
      <option value="">{required ? t("Select a namespace") : t("All namespaces")}</option>
      {names.map(ns => <option key={ns}>{ns}</option>)}</select></label>
  </>;
}
