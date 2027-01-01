"use client";
import { useEffect, useState } from "react";
import { postJson } from "../../lib/auth";
import { t, when } from "../../lib/i18n";
import { explain } from "../../lib/resources";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Ago, Empty, ErrorNote, Severity, useLoad, useRun } from "../shared";

type Item = { id: string; check: string; level: string; cluster_id: string; namespace: string; target: string; deadline: string | null; facts: Record<string, string | number> };
type Settings = { hosts: string[]; certificate_days: number; open_incidents: boolean };
type Data = { items: Item[]; clusters: { cluster_id: string; at: string; version: string; coverage: Record<string, string>; unreachable_hosts: string[] }[]; settings: Settings };

function describe(i: Item): string {
  const known = explain(i); if (known) return known;
  const f = i.facts, days = Number(f.days);
  if (i.check === "certificate") return days < 0 ? t("The certificate has expired.") : t("The certificate expires in {n} days.", { n: Math.floor(days) });
  if (i.check === "kubernetes_version") return days < 0 ? t("This Kubernetes version stopped receiving fixes {n} days ago.", { n: -days }) : t("This Kubernetes version stops receiving fixes in {n} days.", { n: days });
  if (i.check === "deprecated_api") return t("Something still calls this API. Kubernetes {version} removes it.", { version: f.removed_in });
  if (i.check === "service_empty") return t("No pod carries the labels this Service looks for, so every call to it fails.");
  if (i.check === "memory_limit") return t("{container} used {n}% of its memory limit. Suggested limit: {limit}.", { container: f.container, n: f.used_percent, limit: f.suggested_limit });
  if (i.check === "pod_differs") return t(f.metric === "cpu" ? "Pod {pod} uses {own} CPU cores. Its {twins} twins use about {usual}." : "Pod {pod} uses {own} of memory. Its {twins} twins use about {usual}.", f);
  if (i.check === "release_heavier") return t(f.metric === "cpu" ? "Since the release {hours} hours ago, each pod uses {after} CPU cores instead of {before}." : "Since the release {hours} hours ago, each pod uses {after} of memory instead of {before}.", f);
  if (i.check === "release_errors") return t("Since the release {hours} hours ago, there are {after} error lines an hour instead of {before}.", f);
  return t("The autoscaler reached its maximum of {n} pods and cannot add more.", { n: f.max });
}

function Options({ settings, onSaved }: { settings: Settings; onSaved: () => void }) {
  const [hosts, setHosts] = useState(settings.hosts.join("\n")), [days, setDays] = useState(settings.certificate_days), [open, setOpen] = useState(settings.open_incidents), { busy, error, run } = useRun();
  return <details className="ops-panel"><summary><strong>{t("Settings")}</strong></summary><form className="ui-form" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson("/api/warnings/settings", { hosts: hosts.split(/[\s,]+/).filter(Boolean), certificate_days: days, open_incidents: open }))) onSaved(); }}>
    <label>{t("Other host names to check, one per line")}<textarea rows={4} value={hosts} onChange={e => setHosts(e.target.value)} placeholder="shop.example.com" /><small>{t("Hosts in your Ingress resources are checked automatically.")}</small></label>
    <label>{t("Warn this many days before a certificate expires")}<input type="number" min={2} max={180} value={days} onChange={e => setDays(Number(e.target.value))} /></label>
    <label className="ui-check"><input type="checkbox" checked={open} onChange={e => setOpen(e.target.checked)} />{t("Open an incident for nodes, volumes and certificates that fail or are about to")}</label>
    <ErrorNote text={error} /><button className="ops-button" disabled={!!busy}>{t("Save")}</button></form></details>;
}

function Warnings({ me }: { me: Me }) {
  const { data, error, reload } = useLoad<Data>("/api/warnings", 120);
  const [saved, setSaved] = useState(false);
  useEffect(() => { if (saved) { const timer = setTimeout(() => setSaved(false), 4000); return () => clearTimeout(timer); } }, [saved]);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const down = data.clusters.flatMap(c => c.unreachable_hosts);
  return <>
    <header className="ops-heading"><div><h1>{t("Early warnings")}</h1><p>{t("Problems with a date on them, found before users notice.")}</p></div></header>
    <ErrorNote text={error} />{saved && <p role="status" className="ops-callout">{t("Saved. The next check runs within 10 minutes.")}</p>}
    <section className="ops-panel">{data.items.length ? <ul className="ui-findings">{data.items.map(i => <li key={i.id}><Severity value={i.level} /><div><b>{i.check === "cluster_full" ? t(i.target === "cpu" ? "CPU" : "Memory") : i.target}</b> <small>{t(`check:${i.check}`)}, {i.cluster_id}{i.namespace && ` / ${i.namespace}`}</small><p>{describe(i)}{i.deadline && <small> ({when(i.deadline)})</small>}</p><p>{t(`check-fix:${i.check}`)}</p></div></li>)}</ul>
      : <Empty title={data.clusters.length ? t("Nothing is about to break.") : t("The first check has not finished yet.")}>{!data.clusters.length && t("It runs a few minutes after the collector starts, then every 10 minutes.")}</Empty>}</section>
    {data.clusters.length > 0 && <section className="ops-panel"><h2>{t("What was checked")}</h2>{data.clusters.map(c => <div className="ui-line" key={c.cluster_id}><div><strong>{c.cluster_id}</strong> <small>Kubernetes {c.version || "—"}, <Ago at={c.at} /></small></div>
      <small>{c.coverage.volumes === "available" ? t("Volumes: checked") : c.coverage.volumes === "no_data" ? t("Volumes: Prometheus has no volume data") : t("Volumes and old APIs: need Prometheus")}</small></div>)}
      {down.length > 0 && <p className="ops-subtle">{t("Could not connect on port 443: {list}", { list: down.join(", ") })}</p>}</section>}
    {atLeast(me.role, "admin") && <Options key={JSON.stringify(data.settings)} settings={data.settings} onSaved={() => { setSaved(true); void reload(); }} />}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Warnings me={me} />}</Gate></main>; }
