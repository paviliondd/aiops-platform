"use client";
import { useState } from "react";
import { getJson } from "../../lib/auth";
import { pick, t, when, type Localized } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Ago, place, Empty, ErrorNote, Severity, State, Status, usePolling, type Cluster } from "../shared";

type Row = { id: string; namespace: string; pod: string; workload: { kind: string; name: string }; signals: string[]; severity: string; status: string;
  assignee: string | null; first_seen: string; analysis_status: string; title: Localized | null };
type Pattern = { id: string; namespace: string; workload: string; severity: string; sample: string; total: number; last_seen: string; series?: { at: string; count: number }[] };
type Overview = {
  clusters: Cluster[]; incidents: { active: number; critical: number; unacknowledged: number; items: Row[] };
  approvals_pending: number | null; error_logs: { patterns_24h: number; items: Pattern[] };
  services: Record<string, number>; oncall: string[]; slos_at_risk: { id: string; name: string; state: string; budget_used: number | null }[]; warnings: { high: number; medium: number };
  workers: Record<string, "up" | "down" | "unknown">; llm_configured: boolean; llm_available: boolean;
};

const STATES = ["degraded", "critical", "warning", "unknown", "normal"];

function Setup({ data, me }: { data: Overview; me: Me }) {
  const notes: { key: string; text: string; href?: string; link?: string }[] = [];
  if (!data.clusters.length) notes.push({ key: "none", text: t("No cluster is available to your account.") });
  data.clusters.filter(c => c.reachable === false).forEach(c => notes.push({ key: c.id, text: t("Cluster {name} is not answering. The data below may be old.", { name: c.display_name }) }));
  if (data.workers.collector !== "up") notes.push({ key: "collector", text: t("The collector is not reporting. New incidents are not being detected.") });
  if (data.workers["log-scanner"] === "down") notes.push({ key: "scanner", text: t("Log scanning has stopped. New error logs are not being stored.") });
  if (!data.llm_configured) notes.push({ key: "llm", text: t("No AI provider yet. Incidents are diagnosed with built-in rules only."), href: atLeast(me.role, "admin") ? "/llm" : undefined, link: t("Set up AI") });
  else if (!data.llm_available) notes.push({ key: "llm", text: t("Automatic AI analysis is paused until the budget resets."), href: "/llm", link: t("View usage") });
  if (!notes.length) return null;
  return <section className="ui-notes" aria-label={t("System notices")}>{notes.map(n => <p key={n.key}><span aria-hidden="true">● </span>{n.text}{n.href && <> <a href={n.href}>{n.link}</a></>}</p>)}</section>;
}

function View({ me }: { me: Me }) {
  const [data, setData] = useState<Overview | null>(null), [error, setError] = useState(""), [at, setAt] = useState("");
  usePolling(() => {
    getJson<Overview>("/api/overview").then(value => { setData(value); setError(""); setAt(new Date().toISOString()); }).catch((e: Error) => setError(e.message));
  }, 30, "overview");
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const { incidents, error_logs: logs } = data;
  const headline = incidents.critical ? t("{n} critical incidents need you", { n: incidents.critical })
    : incidents.active ? t("{n} incidents are open", { n: incidents.active }) : t("No open incidents");
  return <>
    <header className="ops-heading"><div><h1>{headline}</h1><p>{t("Updated {time}. Refreshes every 30 seconds.", { time: when(at) })}</p></div></header>
    <ErrorNote text={error && `${t("Showing the last data received.")} ${error}`} />
    <Setup data={data} me={me} />
    <div className="now-metrics">
      <a className="now-metric" href="/incidents"><span>{t("Open incidents")}</span><strong>{incidents.active}</strong><small>{t("{n} critical", { n: incidents.critical })}</small></a>
      <a className="now-metric" href="/incidents"><span>{t("Waiting for someone")}</span><strong>{incidents.unacknowledged}</strong><small>{t("Not acknowledged yet")}</small></a>
      {data.approvals_pending !== null && <a className="now-metric" href="/approvals"><span>{t("Waiting for approval")}</span><strong>{data.approvals_pending}</strong><small>{t("Requests expire after 10 minutes")}</small></a>}
      <a className="now-metric" href="/logs"><span>{t("Error log patterns")}</span><strong>{logs.patterns_24h}</strong><small>{t("In the last 24 hours")}</small></a>
    </div>
    <section className="ops-panel ui-glance" aria-label={t("At a glance")}>
      <a href="/services"><span>{t("Services")}</span>{STATES.filter(s => data.services[s]).map(s => <span key={s}><State value={s} /> <b>{data.services[s]}</b></span>)}{!Object.values(data.services).some(Boolean) && <small>{t("No services yet.")}</small>}</a>
      <a href="/oncall"><span>{t("On call now")}</span><b>{data.oncall.join(", ") || t("nobody")}</b></a>
      <a href="/slo"><span>{t("SLOs at risk")}</span><b>{data.slos_at_risk.map(s => s.name).join(", ") || t("none")}</b></a>
      <a href="/warnings"><span>{t("Early warnings")}</span><b>{data.warnings.high + data.warnings.medium}</b>{data.warnings.high > 0 && <small>{t("{n} urgent", { n: data.warnings.high })}</small>}</a>
    </section>
    <div className="now-columns">
      <section className="ops-panel"><h2>{t("Handle first")}</h2>
        {incidents.items.map(row => <a className="ui-row" key={row.id} href={`/incidents?incident=${row.id}`}>
          <div className="ui-row-top"><Severity value={row.severity} /><Status value={row.status} /><small><Ago at={row.first_seen} /></small></div>
          <strong>{row.workload.name}</strong>
          <p>{pick(row.title) || row.signals.join(", ")}</p>
          <small>{place(row.namespace)}{row.assignee ? ` · ${t("Assigned to {name}", { name: row.assignee })}` : ""}{row.analysis_status === "complete" ? ` · ${t("AI analysis ready")}` : ""}</small>
        </a>)}
        {!incidents.items.length && <Empty title={t("Nothing needs attention.")}>{t("New incidents appear here within a few seconds of detection.")}</Empty>}
        {incidents.active > incidents.items.length && <a href="/incidents">{t("View all {n} incidents", { n: incidents.active })}</a>}
      </section>
      <section className="ops-panel"><h2>{t("Most frequent error logs")}</h2>
        {logs.items.map(p => <a className="ui-row" key={p.id} href={`/logs?pattern=${p.id}`}>
          <div className="ui-row-top"><Severity value={p.severity} /><small>{t("{n} times", { n: p.total })} · <Ago at={p.last_seen} /></small></div>
          <strong>{p.workload}</strong><code>{p.sample}</code>
        </a>)}
        {!logs.items.length && <Empty title={t("No error logs in the last 24 hours.")} />}
      </section>
    </div>
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <View me={me} />}</Gate></main>; }
