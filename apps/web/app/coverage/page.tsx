"use client";
import { useState } from "react";
import Link from "next/link";
import { t } from "../../lib/i18n";
import Gate from "../Gate";
import { Ago, Empty, ErrorNote, useLoad } from "../shared";

type Rule = { apiGroups: string[]; resources: string[]; verbs: string[]; scope: "cluster" | "namespace" };
type Item = { id: string; what: string; cluster_id: string | null; state: "gap" | "partial" | "off" | "read"; reason: string | null; namespaces: string[]; namespace_count: number; namespace_total: number | null;
  at: string | null; rule: Rule | null; facts: Record<string, string | number> };
type Report = { at: string; items: Item[]; counts: Record<Item["state"], number> };
const GROUPS: [Item["state"], string][] = [["gap", "Cannot be read"], ["partial", "Read only in part"], ["off", "Not turned on"], ["read", "Can be read"]];
const MARK = { gap: "▲", partial: "●", off: "○", read: "✓" };

const yaml = (r: Rule) => `# ${r.scope === "cluster" ? "ClusterRole" : "Role"}\n- apiGroups: ${JSON.stringify(r.apiGroups)}\n  resources: ${JSON.stringify(r.resources)}\n  verbs: ${JSON.stringify(r.verbs)}`;

function Permission({ rule }: { rule: Rule }) {
  const [copied, setCopied] = useState(false), text = yaml(rule);
  return <details className="cover-fix"><summary>{t("Show the permission it needs")}</summary>
    <p>{t("Add this rule to the role of the account AIOps reads with. It only reads.")}</p><pre className="ops-code">{text}</pre>
    {/* Browsers allow the clipboard on HTTPS only; without it the text can still be selected. */}
    {typeof navigator !== "undefined" && navigator.clipboard && <button type="button" className="ui-button" onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true), () => undefined)}>{t(copied ? "Copied" : "Copy")}</button>}
  </details>;
}

function Row({ item: i }: { item: Item }) {
  const f = i.facts, partial = i.state === "partial" && i.namespace_count > 0;
  return <li className={`cover-row cover-${i.state}`}>
    <div><b><span aria-hidden="true">{MARK[i.state]}</span> {t(`data:${i.what}`)}</b><small>{i.cluster_id ?? t("Whole platform")}{f.account ? `, ${t("Account {name}", { name: f.account })}` : ""}</small></div>
    <div>{i.reason && <p>{t(`why:${i.reason}`)}</p>}
      {partial && <p>{t("Missing in {n} of {total} namespaces: {list}", { n: i.namespace_count, total: i.namespace_total ?? "?", list: i.namespaces.slice(0, 8).join(", ") + (i.namespace_count > 8 ? "…" : "") })}</p>}
      {!!f.unreadable && <p>{t("{n} of {total} containers have unreadable logs.", { n: f.unreadable, total: f.containers })}</p>}
      {!!f.names && <p>{t("No answer from: {list}", { list: f.names })}</p>}
      {!!f.parts && i.state === "partial" && <p>{t("Parts without an answer: {list}", { list: String(f.parts).split(", ").map(p => `${t(`aws-part:${p.split("/")[1]}`)} (${p.split("/")[0]})`).join(", ") })}</p>}
      {i.state !== "read" && !(i.what === "aws" && i.state === "partial") && <p className="cover-effect">{t(`lose:${i.what}`)}</p>}
      {i.rule && <Permission rule={i.rule} />}
      {i.what === "aws" && i.state !== "read" && <Link className="ops-link" href="/aws">{t("Open the AWS page")}</Link>}</div>
    <small>{i.at && <Ago at={i.at} />}</small></li>;
}

function Coverage() {
  const { data, error } = useLoad<Report>("/api/coverage", 60);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const open = data.counts.gap + data.counts.partial;
  return <>
    <header className="ops-heading"><div><h1>{t("Coverage")}</h1><p>{t("What AIOps can read, and what it cannot. A quiet page means little if nobody was looking.")}</p></div></header>
    <ErrorNote text={error} />
    {!data.items.length ? <Empty title={t("No source matches.")} /> : <>
      <div className="cover-bar" aria-hidden="true">{GROUPS.map(([state]) => data.counts[state] > 0 && <i key={state} className={`cover-${state}`} style={{ flexGrow: data.counts[state] }} />)}</div>
      <p className="cover-sum" role="status">{open ? t("{n} sources need attention.", { n: open }) : t("Everything that is turned on can be read.")}</p>
      {GROUPS.map(([state, title]) => { const rows = data.items.filter(i => i.state === state); return rows.length > 0 && <details className="ops-panel cover-group" key={state} open={state !== "read"}>
        <summary><h2>{t(title)}</h2><span>{rows.length}</span></summary><ul>{rows.map(i => <Row key={i.id} item={i} />)}</ul></details>; })}</>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Coverage />}</Gate></main>; }
