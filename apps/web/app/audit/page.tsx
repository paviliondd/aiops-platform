"use client";

import { t, when } from "../../lib/i18n";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { actionText, targetLink, targetText, type Named } from "../../lib/audit";
import { apiFetch, apiRequest, errorText } from "../../lib/auth";
import Gate from "../Gate";
import { Empty, ErrorNote } from "../shared";

type Entry = {
  seq: number; ts: string; actor: string; action: string; target: string;
  details: unknown; prev_hash: string; hash: string;
};
type Names = { names: Record<string, Named>; people: Record<string, string> };
const emptyFilters = { actor: "", action: "", since: "", until: "" };

type Verify = { ok: boolean; checked: number; head: string | null; bad_seq: number | null; reason: string | null };

function Target({ entry, known }: { entry: Entry; known: Names }) {
  const named = known.names[entry.target], href = targetLink(named), text = targetText(entry.target, named, known.people[entry.target]);
  return <>{href ? <Link href={href}>{text}</Link> : <span title={entry.target}>{text}</span>}{named?.text && <small className="audit-code">{named.text}</small>}
    {named?.kind === "approval" && <small className="audit-code">{t("{name} asked", { name: known.people[named.requested_by ?? ""] ?? named.requested_by ?? "" })}</small>}</>;
}

function AuditView() {
  const [items, setItems] = useState<Entry[]>([]);
  const [known, setKnown] = useState<Names>({ names: {}, people: {} });
  const [next, setNext] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [verify, setVerify] = useState<Verify | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState(emptyFilters);
  const [query, setQuery] = useState("");

  const load = useCallback(async (queryString: string, before?: number) => {
    setLoading(true);
    setErr(null);
    try {
      const r = await apiFetch(`/api/audit?limit=25&${queryString}${before ? `&before=${before}` : ""}`);
      if (r.status !== 200) throw new Error(errorText(r.status, r.body));
      const b = r.body as Names & { items: Entry[]; next_before: number | null };
      setItems((prev) => (before ? [...prev, ...b.items] : b.items));
      setKnown((prev) => ({ names: { ...prev.names, ...b.names }, people: { ...prev.people, ...b.people } }));
      setNext(b.next_before);
    } catch (e) {
      setErr(e instanceof Error ? e.message : t("Could not reach the API"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load("");
  }, [load]);

  function applyFilters() {
    const params = new URLSearchParams();
    if (filters.actor.trim()) params.set("actor", filters.actor.trim());
    if (filters.action.trim()) params.set("action", filters.action.trim());
    if (filters.since) params.set("since", new Date(filters.since).toISOString());
    if (filters.until) params.set("until", new Date(filters.until).toISOString());
    const nextQuery = params.toString();
    setQuery(nextQuery);
    setItems([]);
    setNext(null);
    void load(nextQuery);
  }

  async function download() {
    setLoading(true);
    setErr(null);
    try {
      const response = await apiRequest(`/api/audit/export?${query}`);
      if (!response.ok) throw new Error(errorText(response.status, await response.json()));
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "aiops-audit.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setErr(e instanceof Error ? e.message : t("Could not load the report."));
    } finally {
      setLoading(false);
    }
  }

  async function runVerify() {
    setBusy(true);
    const r = await apiFetch("/api/audit/verify");
    setBusy(false);
    if (r.status === 200) setVerify(r.body as Verify);
    else setErr(errorText(r.status, r.body));
  }

  const seen = [...new Set(items.map(e => e.action))].sort();
  return <>
    <header className="ops-heading"><div><h1>{t("Audit log")}</h1><p>{t("Who did what, and when. Each entry carries the hash of the one before it, so an edit or a gap shows.")}</p></div>
      <div className="ui-actions"><button type="button" className="ui-button" disabled={loading} onClick={() => void download()}>{t("Download 200 entries")}</button>
      <button className="ui-button" onClick={runVerify} disabled={busy}>{busy ? t("Verifying…") : t("Check that nothing was altered")}</button></div></header>
    {verify && <p role="status" className="ops-callout"><span className={verify.ok ? "coverage-ok" : "coverage-missing"}>{verify.ok ? t("Nothing was altered") : t("The log was altered")}</span>{" "}
      {verify.ok ? t("{n} entries checked.", { n: verify.checked }) : t("First bad entry: {n}. {reason}", { n: verify.bad_seq ?? "?", reason: verify.reason ?? "" })}</p>}
    <form onSubmit={(e) => { e.preventDefault(); applyFilters(); }} className="ui-filters">
      <label>{t("User")}<input maxLength={200} value={filters.actor} onChange={(e) => setFilters({ ...filters, actor: e.target.value })} /></label>
      <label>{t("Action")}<input maxLength={150} list="audit-actions" placeholder="approval.approved" value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })} />
        <datalist id="audit-actions">{seen.map(a => <option key={a} value={a}>{actionText(a)}</option>)}</datalist></label>
      <label>{t("From")}<input type="datetime-local" value={filters.since} onChange={(e) => setFilters({ ...filters, since: e.target.value })} /></label>
      <label>{t("Until")}<input type="datetime-local" value={filters.until} onChange={(e) => setFilters({ ...filters, until: e.target.value })} /></label>
      <button className="ui-button" disabled={loading}>{t("Apply filters")}</button>
    </form>
    <ErrorNote text={err ?? ""} />
    <section className="ops-panel">{items.length === 0 ? !err && (loading ? <p role="status">{t("Loading…")}</p> : <Empty title={t("No entries found.")} />)
      : <div className="ui-scroll"><table className="ops-table audit-table"><thead><tr>{["Time", "User", "Action", "Target"].map(h => <th key={h}>{t(h)}</th>)}</tr></thead>
        <tbody>{items.map(e => <tr key={e.seq}><td>{when(e.ts)}</td><td>{known.people[e.actor] ?? e.actor}{known.people[e.actor] && <small className="audit-code">{e.actor}</small>}</td>
          <td><span className={/denied|failed|refused/.test(e.action) ? "coverage-missing" : undefined}>{actionText(e.action)}</span>
            <details><summary>{t("Details of entry {n}", { n: e.seq })}</summary><pre className="ops-code log-text">{e.action}{e.target && `\n${e.target}`}{"\n"}{JSON.stringify(e.details, null, 2)}{"\n"}{e.hash}</pre></details></td>
          <td className="audit-target"><Target entry={e} known={known} /></td></tr>)}</tbody></table></div>}
      {next && <button className="ui-button" disabled={loading} onClick={() => void load(query, next)}>{t("Load more")}</button>}</section>
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="approver">{() => <AuditView />}</Gate></main>; }
