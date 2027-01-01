"use client";
import { useState } from "react";
import { getJson } from "../../lib/auth";
import { pick, t, when, type Localized } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Ago, place, Empty, ErrorNote, Severity, State, usePolling, type Cluster } from "../shared";
import { Track } from "../Track";
import type { Linked, Stage } from "../../lib/story";

type Row = { id: string; namespace: string; pod: string; workload: { kind: string; name: string }; signals: string[]; severity: string; status: string;
  assignee: string | null; first_seen: string; opened_at?: string | null; analysis_status: string; title: Localized | null; stage: Stage; affected: Linked[] };
type Pattern = { id: string; namespace: string; workload: string; severity: string; sample: string; total: number; last_seen: string; series?: { at: string; count: number }[] };
type Overview = {
  clusters: Cluster[]; incidents: { active: number; critical: number; unacknowledged: number; problems: number; stages: { analyze: number; resolve: number; validate: number; done: number }; items: Row[] };
  approvals_pending: number | null; accounts_waiting?: number | null; error_logs: { patterns_24h: number; items: Pattern[] };
  services: Record<string, number>; oncall: string[]; slos_at_risk: { id: string; name: string; state: string; budget_used: number | null }[]; warnings: { high: number; medium: number };
  workers: Record<string, "up" | "down" | "unknown" | "off">; llm_configured: boolean; llm_available: boolean; llm_refusal?: string | null;
};

const STATES = ["degraded", "critical", "warning", "unknown", "normal"];

function Setup({ data, me }: { data: Overview; me: Me }) {
  const notes: { key: string; text: string; href?: string; link?: string }[] = [];
  if (!data.clusters.length) notes.push({ key: "none", text: t("No cluster is available to your account.") });
  data.clusters.filter(c => c.reachable === false).forEach(c => notes.push({ key: c.id, text: t("Cluster {name} is not answering. The data below may be old.", { name: c.display_name }) }));
  if (data.workers.collector !== "up") notes.push({ key: "collector", text: t("The collector is not reporting. New incidents are not being detected.") });
  if (data.workers["log-scanner"] === "down") notes.push({ key: "scanner", text: t("Log scanning has stopped. New error logs are not being stored.") });
  if (data.workers.backup === "down") notes.push({ key: "backup", text: t("There is no new backup. Run ./install.sh backup on the server to see the error.") });
  if (!data.llm_configured) notes.push({ key: "llm", text: t("No AI provider yet. Incidents are diagnosed with built-in rules only."), href: atLeast(me.role, "admin") ? "/llm" : undefined, link: t("Set up AI") });
  else if (data.llm_refusal) notes.push({ key: "llm", text: t(`error:${data.llm_refusal}`), href: "/llm", link: t("AI provider") });
  else if (!data.llm_available) notes.push({ key: "llm", text: t("Automatic AI analysis is paused until the budget resets."), href: "/llm", link: t("View usage") });
  if (!notes.length) return null;
  return <section className="ui-notes" aria-label={t("System notices")}>{notes.map(n => <p key={n.key}><span aria-hidden="true">● </span>{n.text}{n.href && <> <a href={n.href}>{n.link}</a></>}</p>)}</section>;
}

const COLUMNS = ["detect", "analyze", "resolve", "validate"] as const;

/** Every open problem on the same four-stage line, so one look tells what is stuck and where. */
function Rail({ incidents }: { incidents: Overview["incidents"] }) {
  const folded = incidents.active - incidents.problems, { stages } = incidents;
  const count = { detect: incidents.active, analyze: stages.analyze, resolve: stages.resolve, validate: stages.validate };
  return <section className="rail" aria-label={t("Problems by stage")}>
    <div className="rail-head"><p>{folded > 0 ? t("{n} incidents grouped into {m} problems", { n: incidents.active, m: incidents.problems }) : t("{n} fixed in the last 24 hours", { n: stages.done })}</p>
      <ol>{COLUMNS.map(name => <li key={name}><span>{t(`stage:${name}`)}</span> <b>{count[name]}</b></li>)}</ol></div>
    {incidents.items.map(row => <a key={row.id} className="rail-row" href={`/incidents?incident=${row.id}`}>
      <span className="rail-what"><strong>{row.workload.name}</strong> <Severity value={row.severity} />
        <span>{pick(row.title) || row.signals.join(", ")}</span>
        <small>{place(row.namespace)}, <Ago at={row.opened_at ?? row.first_seen} />. {row.assignee ? t("{name} is on it", { name: row.assignee }) : t("Nobody has taken it yet")}{row.affected.length > 0 && <>. {t("Also affected: {names}", { names: row.affected.map(a => a.name).join(", ") })}</>}</small></span>
      <Track stage={row.stage} />
    </a>)}
    {!incidents.items.length && <div className="rail-clear"><strong>{t("Nothing needs attention.")}</strong><p>{t("New incidents appear here within a few seconds of detection.")}</p></div>}
    {incidents.problems > incidents.items.length && <a className="rail-more" href="/incidents">{t("View all {n} incidents", { n: incidents.active })}</a>}
  </section>;
}

function View({ me }: { me: Me }) {
  const [data, setData] = useState<Overview | null>(null), [error, setError] = useState(""), [at, setAt] = useState("");
  usePolling(() => {
    getJson<Overview>("/api/overview").then(value => { setData(value); setError(""); setAt(new Date().toISOString()); }).catch((e: Error) => setError(e.message));
  }, 30, "overview");
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const { incidents, error_logs: logs } = data;
  const headline = incidents.critical ? t("{n} critical problems need you", { n: incidents.critical })
    : incidents.problems ? t("{n} problems are open", { n: incidents.problems }) : t("Everything is running normally");
  const health = STATES.filter(s => data.services[s]);
  return <>
    <header className="ops-heading"><div><h1>{headline}</h1><p>{t("Updated {time}. Refreshes every 30 seconds.", { time: when(at) })}</p></div></header>
    <ErrorNote text={error && `${t("Showing the last data received.")} ${error}`} />
    <Setup data={data} me={me} />
    <Rail incidents={incidents} />
    <div className="now-columns">
      <section><h2>{t("Around it")}</h2><dl className="around">
        <div><dt><a href="/services">{t("Services")}</a></dt><dd>{health.map(s => <span key={s}><State value={s} /> {data.services[s]}</span>)}{!health.length && t("No services yet.")}</dd></div>
        {data.approvals_pending !== null && <div><dt><a href="/approvals">{t("Waiting for approval")}</a></dt><dd>{data.approvals_pending || t("none")}</dd></div>}
        {!!data.accounts_waiting && <div><dt><a href="/users">{t("People asking for an account")}</a></dt><dd>{data.accounts_waiting}</dd></div>}
        <div><dt><a href="/oncall">{t("On call now")}</a></dt><dd>{data.oncall.join(", ") || t("nobody")}</dd></div>
        <div><dt><a href="/warnings">{t("Early warnings")}</a></dt><dd>{data.warnings.high + data.warnings.medium || t("none")}{data.warnings.high > 0 && <span className="ui-warn">{t("{n} urgent", { n: data.warnings.high })}</span>}</dd></div>
        <div><dt><a href="/slo">{t("SLOs at risk")}</a></dt><dd>{data.slos_at_risk.map(s => s.name).join(", ") || t("none")}</dd></div>
      </dl></section>
      <section><h2>{t("Most frequent error logs")}</h2>
        {logs.items.map(p => <a className="ui-row" key={p.id} href={`/logs?pattern=${p.id}`}>
          <div className="ui-row-top"><strong>{p.workload.split("/")[1] ?? p.workload}</strong><small>{t("{n} times", { n: p.total })}, <Ago at={p.last_seen} /></small></div>
          <code>{p.sample}</code>
        </a>)}
        {!logs.items.length && <Empty title={t("No error logs in the last 24 hours.")} />}
      </section>
    </div>
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <View me={me} />}</Gate></main>; }
