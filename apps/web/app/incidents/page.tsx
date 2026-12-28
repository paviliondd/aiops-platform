"use client";
import { useEffect, useState } from "react";
import { getJson } from "../../lib/auth";
import { pick, t } from "../../lib/i18n";
import { incidentTarget } from "../../lib/scope-link";
import type { Me } from "../../lib/useMe";
import Gate from "../Gate";
import type { Board } from "../../lib/story";
import { Ago, place, Empty, ErrorNote, ScopeFilter, Severity, useClusters, useLoad, usePolling } from "../shared";
import { Track } from "../Track";
import Detail, { type Incident } from "./Detail";

type Page = { items: Incident[]; total: number; offset: number; limit: number; next_offset: number | null };
const VIEWS = [["active", "Open"], ["resolved", "Resolved"], ["", "All"]] as const;
const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function Incidents({ me }: { me: Me }) {
  const { clusters, error: clusterError } = useClusters();
  const [view, setView] = useState<string>("active"), [cluster, setCluster] = useState(""), [namespace, setNamespace] = useState("");
  const [severity, setSeverity] = useState(""), [draft, setDraft] = useState(""), [q, setQ] = useState(""), [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Page | null>(null), [selected, setSelected] = useState(""), [error, setError] = useState(""), [reload, setReload] = useState(0);

  useEffect(() => {
    // Notifications link with ?incident=<id>; older links carry the scope and #<id>.
    const direct = new URLSearchParams(window.location.search).get("incident") ?? "";
    if (UUID.test(direct)) { setSelected(direct.toLowerCase()); setView(""); }
  }, []);
  useEffect(() => {
    if (!clusters.length || new URLSearchParams(window.location.search).has("incident")) return;
    try {
      const { scope, id } = incidentTarget(window.location.search, window.location.hash, clusters);
      if (scope) { setCluster(scope.cluster); setNamespace(scope.namespace); }
      if (id) { setSelected(id); setView(""); }
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }, [clusters]);

  const { data: board } = useLoad<Board>("/api/incident-board", 30);
  const filters = new URLSearchParams({ limit: "20", offset: String(offset) });
  Object.entries({ status: view, cluster_id: cluster, namespace, severity, q }).forEach(([k, v]) => { if (v) filters.set(k, v); });
  const query = filters.toString();
  usePolling(() => {
    getJson<Page>(`/api/incidents?${query}`).then(r => { setPage(r); setError(""); }).catch((e: Error) => setError(e.message));
  }, 30, `${query}#${reload}`);
  // Incidents that follow from another one stand right under it, so the list reads as problems and not as alerts.
  const origin = (id: string) => board?.related[id]?.origin?.id, here = new Set(page?.items.map(r => r.id));
  const roots = (page?.items ?? []).filter(r => !here.has(origin(r.id) ?? "")), rows = roots.flatMap(r => [r, ...(page?.items ?? []).filter(x => origin(x.id) === r.id)]);
  const first = rows[0]?.id ?? "";
  useEffect(() => { if (first && board && !selected && window.innerWidth > 900 && !window.location.search && !window.location.hash) setSelected(first); }, [first, selected, board]);
  function narrow(change: () => void) { change(); setOffset(0); }
  function select(id: string) {
    setSelected(id);
    window.history.replaceState(null, "", id ? `/incidents?incident=${id}` : "/incidents");
    if (id && window.innerWidth <= 900) window.scrollTo({ top: 0 });
  }

  return <>
    <header className="ops-heading"><div><h1>{t("Incidents")}</h1><p>{t("Failures with the same cause stand under the one that started them. Each closes on its own once the workload stays healthy.")}</p></div></header>
    <div className="ops-tabs" role="group" aria-label={t("Incident status")}>{VIEWS.map(([value, label]) =>
      <button key={label} className={view === value ? "active" : ""} aria-pressed={view === value} onClick={() => narrow(() => setView(value))}>{t(label)}</button>)}</div>
    <form className="ui-filters" onSubmit={e => { e.preventDefault(); narrow(() => setQ(draft.trim())); }}>
      <label className="ui-grow">{t("Search")}<input type="search" maxLength={200} placeholder={t("Workload, pod or failure type")} value={draft} onChange={e => { setDraft(e.target.value); if (!e.target.value) setQ(""); }} /></label>
      <ScopeFilter external clusters={clusters} cluster={cluster} namespace={namespace} onChange={(c, n) => narrow(() => { setCluster(c); setNamespace(n); })} />
      <label>{t("Severity")}<select value={severity} onChange={e => narrow(() => setSeverity(e.target.value))}><option value="">{t("All")}</option><option value="critical">{t("severity:critical")}</option><option value="warning">{t("severity:warning")}</option></select></label>
      <button className="ui-button">{t("Search")}</button>
    </form>
    <ErrorNote text={error || clusterError} />
    <div className="ui-split" data-open={!!selected}>
      <section className="ops-panel ui-list" aria-label={t("Incident list")}>
        {!page ? <p role="status">{t("Loading…")}</p> : <>
          {rows.map(row => <button key={row.id} className={`ui-row${here.has(origin(row.id) ?? "") ? " follows" : ""}`} aria-pressed={selected === row.id} onClick={() => select(row.id)}>
            <div className="ui-row-top"><strong>{row.workload.name}</strong><Severity value={row.severity} /></div>
            <p>{pick(row.diagnosis?.findings?.[0]?.title) || row.signals.join(", ")}</p>
            <Track stage={row.status === "resolved" ? "done" : board?.stages[row.id] ?? "analyze"} />
            <small><Ago at={row.opened_at ?? row.first_seen} />, {place(row.namespace)}{row.assignee ? `, ${row.assignee}` : ""}{row.reopened_count ? `, ${t("came back {n} times", { n: row.reopened_count })}` : ""}</small>
          </button>)}
          {!page.items.length && <Empty title={view === "active" && !q && !namespace && !severity ? t("No open incidents.") : t("Nothing matches these filters.")} />}
          {page.total > page.limit && <div className="history-pagination">
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - page.limit))}>← {t("Previous")}</button>
            <span>{page.offset + 1}–{page.offset + page.items.length} / {page.total}</span>
            <button disabled={page.next_offset === null} onClick={() => setOffset(page.next_offset ?? 0)}>{t("Next")} →</button></div>}
        </>}
      </section>
      {selected ? <Detail key={selected} id={selected} me={me} onOpen={select} onBack={() => select("")} onChanged={() => setReload(n => n + 1)} />
        : <section className="ops-panel ui-placeholder"><Empty title={t("Select an incident")}>{t("You will see the likely cause, what to do and the evidence behind it.")}</Empty></section>}
    </div>
  </>;
}

export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Incidents me={me} />}</Gate></main>; }
