"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { duration, t, when } from "../../lib/i18n";
import { describe, reasonsText, type Action, type Sample, type Snapshot } from "../../lib/story";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Difference } from "../incidents/IncidentChange";
import { Ago, Empty, ErrorNote, usePolling } from "../shared";
import { Watch } from "../Track";
import { Changes, type StackChange } from "../iac/Stacks";

type Approval = {
  id: string; status: string; environment: string; requested_by: string; required_approvals: number;
  approvals: string[]; created_at: string | null; expires_at: string | null; executed_at: string | null;
  decided_by: string | null; decided_reason: string | null; action_hash: string; hash_ok: boolean;
  binding?: { route?: string; cluster_id: string; incident_id?: string; snapshot?: Snapshot; rollback?: { action: Action; window_minutes: number };
    stack?: string; operation?: "create" | "destroy"; account_id?: string; region?: string; counts?: { create: number; update: number; replace: number; delete: number }; changes?: StackChange[] };
  actions: Action[]; argv_preview: string[][];
};
type Execution = { state: string; watch?: Sample[]; recovery?: { verdict: string; basis?: string; reasons?: string[] }; rollback?: { state: string } };

const KINDS = ["rollout_undo", "rollout_restart", "scale", "patch_resource"];
const EXAMPLE = JSON.stringify([{ type: "rollout_restart", kind: "Deployment", namespace: "shop", name: "web" }], null, 2);
const HELP = `rollout_restart: {type, kind, namespace, name}
scale: {type, kind, namespace, name, replicas (0..100)}
rollout_undo: {type, kind, namespace, name, to_revision?}
patch_resource: {type, kind, namespace, name, patch:{spec:{template:{spec:{containers:[{name, resources:{limits:{memory:"512Mi"}}}]}}}}}`;
const UUID = /^[0-9a-f-]{36}$/;

function title(a: Approval): string {
  const known = a.actions.filter(x => KINDS.includes(x?.type));
  return known.length ? known.map(describe).join("; ") : t(`route:${a.binding?.route ?? "other"}`);
}

/** Time left to decide. It counts on its own, because the request really ends then. */
function TimeLeft({ until }: { until: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 5000); return () => clearInterval(timer); }, []);
  const left = (Date.parse(until) - now) / 1000;
  return <span className={left < 120 ? "ui-warn" : undefined}>{left > 0 ? t("{time} left", { time: duration(left) }) : t("status:expired")}</span>;
}

/** What happened after the change ran, minute by minute. */
function Outcome({ id }: { id: string }) {
  const [row, setRow] = useState<Execution | null>(null);
  usePolling(() => { if (!row?.recovery) apiFetch(`/api/executions/${id}`).then(r => { if (r.status === 200) setRow(r.body as Execution); }).catch(() => undefined); }, 20, id);
  if (!row || row.state === "not_claimed") return null;
  const verdict = row.rollback?.state === "succeeded" ? "rolled_back" : row.recovery?.verdict;
  return <div className="outcome">
    {(row.watch?.length ?? 0) > 0 && <Watch samples={row.watch!} over={!!row.recovery} />}
    <p>{verdict ? t(`verdict:${verdict}`) : t(`change-state:${row.state === "succeeded" ? "watching" : row.state}`)}{" "}
      <span className="quiet">{row.rollback && row.rollback.state !== "succeeded" ? t(`undo:${row.rollback.state}`) : reasonsText(row.recovery?.reasons ?? [])}</span></p>
  </div>;
}

function Request({ a, me, onDone }: { a: Approval; me: Me; onDone: () => void }) {
  const [busy, setBusy] = useState(false), [note, setNote] = useState<{ ok: boolean; text: string } | null>(null), [rejecting, setRejecting] = useState(false), [reason, setReason] = useState("");
  const route = a.binding?.route, planOnly = route === "iac_apply", approver = atLeast(me.role, "approver"), mine = a.requested_by === me.username;
  const open = a.status === "pending" || a.status === "approved";

  async function act(what: "approve" | "reject" | "execute") {
    const endpoint = what !== "execute" || !a.binding ? `/api/approvals/${a.id}/${what}`
      : route === "runbook_save" ? `/api/runbooks/executions/${a.id}` : route === "gitops_pr" ? `/api/gitops/executions/${a.id}` : route === "infra_apply" ? `/api/infra/${a.binding.stack}/apply` : `/api/executions/${a.id}`;
    setBusy(true); setNote(null);
    try {
      const r = await apiFetch(endpoint, "POST", what === "reject" ? { reason } : what === "execute" ? { expected_hash: a.action_hash, ...(route === "infra_apply" ? { approval_id: a.id } : {}) } : {});
      if (r.status === 200 || r.status === 202) {
        setRejecting(false);
        setNote({ ok: true, text: what === "execute" ? t("The change was sent. The result appears here.") : `${t(`action:${what}`)}: ${t("succeeded")}` });
      } else setNote({ ok: false, text: errorText(r.status, r.body) });
    } catch { setNote({ ok: false, text: t("Could not reach the API") }); }
    setBusy(false); onDone();
  }

  return <article id={a.id} className={`request${open ? " open" : ""}`}>
    <header><h3>{title(a)}</h3><span className={`ui-status ui-status-${a.status}`}>{planOnly && a.status === "executed" ? t("Validated") : t(`status:${a.status}`)}</span></header>
    <p className="quiet">{t("{name} asked", { name: a.requested_by })} <Ago at={a.created_at} />. {a.binding?.cluster_id && `${t("Cluster")} ${a.binding.cluster_id}, `}{t(`status:${a.environment}`)}.{" "}
      {t("{n} of {all} approvals", { n: a.approvals.length, all: a.required_approvals })}{a.approvals.length > 0 && ` (${a.approvals.join(", ")})`}. {open && a.expires_at && <TimeLeft until={a.expires_at} />}</p>
    {!a.hash_ok && <p className="ui-error" role="alert">{t("The stored content no longer matches its fingerprint. Do not approve it.")}</p>}
    {a.actions.filter(x => KINDS.includes(x?.type)).map((x, i) => <Difference key={i} action={x} before={a.binding?.snapshot} />)}
    {open && a.binding?.rollback && <p className="promise">{a.binding.rollback.action.type === "rollout_undo" ? t("If the workload is not healthy within {n} minutes, revision {revision} is put back automatically. You approve this step too.", { n: a.binding.rollback.window_minutes, revision: a.binding.rollback.action.to_revision ?? "" })
      : t("If the workload is not healthy within {n} minutes, the old values are put back automatically. You approve this step too.", { n: a.binding.rollback.window_minutes })}</p>}
    {route === "infra_apply" && a.binding?.counts && <div><p><strong>{a.binding.stack}</strong>, {a.binding.account_id}, {a.binding.region}. {a.binding.operation === "destroy" ? t("This deletes everything AIOps created for this stack.") : t("AWS charges for what is created.")}</p>
      <Changes counts={a.binding.counts} changes={a.binding.changes ?? []} /></div>}
    {a.binding?.incident_id && <p><a href={`/incidents?incident=${a.binding.incident_id}`}>{t("Open the incident")}</a></p>}
    {a.decided_reason && <p>{t("Reason:")} {a.decided_reason} ({a.decided_by})</p>}
    {a.status === "executed" && a.binding && (!route || route === "hotfix") && <Outcome id={a.id} />}
    {a.status === "executed" && a.binding && !!route && route !== "hotfix" && <p className="quiet">{planOnly ? t("Cloud apply is unavailable.") : t("Used once at {time}.", { time: when(a.executed_at) })}</p>}
    {open && <div className="ui-actions">
      {approver && a.status === "pending" && !a.approvals.includes(me.username) && !mine && <button className="ops-button" disabled={busy} onClick={() => act("approve")}>{t("Approve")}</button>}
      {approver && !planOnly && a.status === "approved" && (route !== "runbook_save" || me.role === "admin") && <button className="ops-button" disabled={busy} onClick={() => act("execute")}>
        {route === "runbook_save" ? t("Apply approved runbook change") : route === "gitops_pr" ? t("Open approved GitOps PR") : a.binding ? t("Execute the approved change") : t("Validate legacy request")}</button>}
      {(approver || mine) && <button className="ui-button" disabled={busy} aria-expanded={rejecting} onClick={() => setRejecting(r => !r)}>{mine ? t("Cancel the request") : t("Reject")}</button>}
      {mine && a.status === "pending" && <span className="quiet">{t("Another user must approve your request.")}</span>}
    </div>}
    {rejecting && open && <form className="ui-form" onSubmit={e => { e.preventDefault(); void act("reject"); }}>
      <label>{t("Reason for rejecting the request")}<input value={reason} maxLength={500} onChange={e => setReason(e.target.value)} /></label>
      <button className="ui-button" disabled={busy}>{mine ? t("Cancel the request") : t("Reject")}</button></form>}
    {note && <p className={note.ok ? "outcome" : "ui-error"} role={note.ok ? "status" : "alert"}>{note.text}</p>}
    <details><summary>{t("Technical details")}</summary>
      {a.argv_preview.length > 0 && <pre className="ops-code">{a.argv_preview.map(v => v.join(" ")).join("\n")}</pre>}
      <p className="quiet">{t("Fingerprint")} <code>{a.action_hash}</code></p>
      <pre className="ops-code">{JSON.stringify(a.binding ?? a.actions, null, 2)}</pre></details>
  </article>;
}

function Create({ onDone }: { onDone: () => void }) {
  const [env, setEnv] = useState("staging"), [json, setJson] = useState(EXAMPLE), [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  async function create(event: React.FormEvent) {
    event.preventDefault();
    let actions: unknown;
    try { actions = JSON.parse(json); } catch { return setNote({ ok: false, text: t("Invalid JSON") }); }
    const r = await apiFetch("/api/approvals", "POST", { environment: env, actions });
    setNote({ ok: r.status === 201, text: r.status === 201 ? t("Request created. Awaiting approval.") : errorText(r.status, r.body) });
    if (r.status === 201) onDone();
  }
  return <details className="ops-panel"><summary>{t("Write a request by hand")}</summary>
    <form className="ui-form ui-form-wide" onSubmit={create}>
      <p className="quiet">{t("Usually you start from an incident, which fills this in. A request written here is only checked, not run.")}</p>
      <label>{t("Environment:")}<select value={env} onChange={e => setEnv(e.target.value)}>{["dev", "staging", "production"].map(v => <option key={v} value={v}>{t(`status:${v}`)}</option>)}</select></label>
      <label>{t("Actions as JSON")}<textarea className="ui-code" rows={7} value={json} onChange={e => setJson(e.target.value)} /></label>
      <details><summary>{t("Supported action examples")}</summary><pre className="ops-code">{HELP}</pre></details>
      <button className="ui-button">{t("Submit request")}</button>
      {note && <p className={note.ok ? undefined : "ui-error"} role={note.ok ? "status" : "alert"}>{note.text}</p>}
    </form></details>;
}

function Approvals({ me }: { me: Me }) {
  const [items, setItems] = useState<Approval[] | null>(null), [error, setError] = useState(""), focused = useRef("");
  const load = useCallback(async () => {
    try {
      const r = await apiFetch("/api/approvals");
      if (r.status !== 200) return setError(errorText(r.status, r.body));
      const recent = (r.body as { items: Approval[] }).items, wanted = window.location.hash.slice(1);
      if (!UUID.test(wanted) || recent.some(i => i.id === wanted)) { setItems(recent); setError(""); return; }
      const one = await apiFetch(`/api/approvals/${wanted}`);
      setItems(one.status === 200 ? [one.body as Approval, ...recent] : recent);
      setError(one.status === 200 ? "" : errorText(one.status, one.body));
    } catch { setError(t("Could not reach the API")); }
  }, []);
  usePolling(() => { void load(); }, 8, "approvals");
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id && id !== focused.current && items?.some(i => i.id === id)) { focused.current = id; document.getElementById(id)?.scrollIntoView({ block: "start" }); }
  }, [items]);
  if (!items) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const waiting = items.filter(a => a.status === "pending" || a.status === "approved"), past = items.filter(a => !waiting.includes(a));
  return <>
    <ErrorNote text={error} />
    <section aria-label={t("Waiting for a decision")}><h2>{t("Waiting for a decision")}</h2>
      {waiting.map(a => <Request key={a.id} a={a} me={me} onDone={load} />)}
      {!waiting.length && <Empty title={t("Nothing is waiting for approval.")}>{t("When someone requests a change from an incident, it appears here for ten minutes.")}</Empty>}</section>
    {past.length > 0 && <section aria-label={t("Decided")}><h2>{t("Decided")}</h2>{past.map(a => <Request key={a.id} a={a} me={me} onDone={load} />)}</section>}
    {atLeast(me.role, "operator") && <Create onDone={load} />}
  </>;
}

export default function Page() {
  return <main className="ops-workspace"><header className="ops-heading"><div><h1>{t("Approvals")}</h1>
    <p>{t("Every change to a cluster needs approval from someone other than the requester. A request is valid for 10 minutes and runs once.")}</p></div></header>
    <Gate min="viewer">{me => <Approvals me={me} />}</Gate></main>;
}
