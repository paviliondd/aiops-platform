"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { atLeast, Me } from "../../lib/useMe";
import { badge, btn, btnDanger, btnPrimary, card, fmtTime, h2, input, mono, muted } from "../../lib/ui";
import Gate from "../Gate";

type Approval = {
  id: string; status: string; environment: string; requested_by: string; required_approvals: number;
  approvals: string[]; created_at: string | null; expires_at: string | null; executed_at: string | null;
  decided_by: string | null; decided_reason: string | null; action_hash: string; hash_ok: boolean;
  binding?: {route?:string;cluster_id: string; target: unknown; preview: unknown; snapshot: unknown};
  actions: unknown[]; argv_preview: string[][]; executed_argv?: string[][]; note?: string;
};

const EXAMPLE = JSON.stringify(
  [{ type: "rollout_restart", kind: "Deployment", namespace: "shop", name: "web" }],
  null,
  2,
);
const HELP = `Supported actions:
- rollout_restart: {type, kind, namespace, name}
- scale: {type, kind, namespace, name, replicas (0..100)}
- rollout_undo: {type, kind, namespace, name, to_revision?}
- patch_resource: {type, kind, namespace, name, patch:{spec:{template:{spec:{containers:[{name, resources:{limits:{memory:"512Mi"}}}]}}}}}
OPA denies access to Secrets, Namespaces, PersistentVolumes, and system namespaces such as kube-system. Shell commands are unsupported.`;

const STATUS_COLOR: Record<string, "green" | "red" | "yellow" | "blue" | "gray"> = {
  pending: "yellow", approved: "green", executed: "blue", rejected: "red", expired: "gray", cancelled: "gray",
};

function RollbackAttachment({forwardId}:{forwardId:string}) {
  const [id,setId]=useState("");const [hash,setHash]=useState("");const [message,setMessage]=useState("");
  return <details><summary>Attach rollback approval to the watchdog</summary><p style={muted}>After execution succeeds, preview the exact inverse change and have another user approve it. Attach the approval during the three-minute watchdog window.</p><label>Inverse approval ID<input style={input} value={id} onChange={e=>setId(e.target.value)}/></label><label>Inverse action hash<input style={input} value={hash} onChange={e=>setHash(e.target.value)}/></label><button style={btn} disabled={!id||! /^[a-f0-9]{64}$/.test(hash)} onClick={async()=>{const r=await apiFetch(`/api/executions/${forwardId}/rollback-approval`,"POST",{rollback_approval_id:id,expected_hash:hash});setMessage(r.status===202?"Approval sent to the workflow. Check the execution result for the watchdog decision.":errorText(r.status,r.body));}}>Attach rollback approval</button><p role="status">{message}</p></details>;
}

function ApprovalsView({ me }: { me: Me }) {
  const [items, setItems] = useState<Approval[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [env, setEnv] = useState("staging");
  const [json, setJson] = useState(EXAMPLE);
  const [createMsg, setCreateMsg] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [execArgv, setExecArgv] = useState<Record<string, string[][]>>({});
  const initialFocus = useRef("");

  const load = useCallback(async () => {
    const r = await apiFetch("/api/approvals");
    if (r.status === 200) {
      const recent = (r.body as { items: Approval[] }).items;
      const focusedId = window.location.hash.slice(1);
      if (/^[0-9a-f-]{36}$/.test(focusedId) && !recent.some((item) => item.id === focusedId)) {
        const focused = await apiFetch(`/api/approvals/${focusedId}`);
        setItems(focused.status === 200 ? [focused.body as Approval, ...recent] : recent);
        setErr(focused.status === 200 ? null : errorText(focused.status, focused.body));
      } else {
        setItems(recent);
        setErr(null);
      }
    } else setErr(errorText(r.status, r.body));
  }, []);

  useEffect(() => {
    load().catch(() => setErr("Could not reach the API"));
    const t = setInterval(() => load().catch(() => {}), 8000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id && id !== initialFocus.current && items.some((item) => item.id === id)) {
      initialFocus.current = id;
      document.getElementById(id)?.scrollIntoView({ block: "start" });
    }
  }, [items]);

  async function create() {
    let actions: unknown;
    try {
      actions = JSON.parse(json);
    } catch {
      return setCreateMsg("Invalid JSON");
    }
    const r = await apiFetch("/api/approvals", "POST", { environment: env, actions });
    setCreateMsg(r.status === 201 ? "Request created. Awaiting approval." : errorText(r.status, r.body));
    if (r.status === 201) load();
  }

  async function act(a: Approval, what: "approve" | "reject" | "execute") {
    const body = what === "reject" ? { reason } : what === "execute" ? { expected_hash: a.action_hash } : undefined;
    const endpoint = what === "execute" && a.binding ? (a.binding.route==="runbook_save"?`/api/runbooks/executions/${a.id}`:a.binding.route==="gitops_pr"?`/api/gitops/executions/${a.id}`:`/api/executions/${a.id}`) : `/api/approvals/${a.id}/${what}`;
    const r = await apiFetch(endpoint, "POST", body ?? {});
    setMsgs((m) => ({ ...m, [a.id]: (r.status === 200 || r.status === 202) ? `${what}: ${r.status === 202 ? "queued. Check execution for the final result." : "succeeded"}` : errorText(r.status, r.body) }));
    if (what === "execute" && r.status === 200 && a.binding) {setMsgs(m=>({...m,[a.id]:JSON.stringify(r.body)}));}
    else if (what === "execute" && r.status === 200) {
      const argv = (r.body as Approval).executed_argv ?? [];
      setExecArgv((m) => ({ ...m, [a.id]: argv }));
    }
    load();
  }

  const canApprove = atLeast(me.role, "approver");
  const canCreate = atLeast(me.role, "operator");

  return (
    <>
      {canCreate && <section style={card}>
        <h2 style={h2}>Create an action request</h2>
        <p style={{ ...muted, marginTop: 0 }}>
          A different user must approve your request. Production requires two reviewers. Requests expire in 10 minutes.
        </p>
        <label style={muted}>Environment: </label>
        <select style={{ ...input, width: "auto", marginBottom: 10 }} value={env} onChange={(e) => setEnv(e.target.value)}>
          <option>dev</option><option>staging</option><option>production</option>
        </select>
        <textarea style={{ ...input, ...mono, minHeight: 130 }} value={json} onChange={(e) => setJson(e.target.value)} />
        <details style={{ marginTop: 8 }}>
          <summary style={{ cursor: "pointer", ...muted }}>Supported action examples</summary>
          <pre style={{ ...mono, whiteSpace: "pre-wrap" }}>{HELP}</pre>
        </details>
        <button style={{ ...btnPrimary, marginTop: 10 }} onClick={create}>Submit request</button>
        {createMsg && <p style={{ color: createMsg.startsWith("Request created") ? "#7ee2a0" : "#ff8a8a" }}>{createMsg}</p>}
      </section>}

      <section style={card}>
        <h2 style={h2}>Recent requests</h2>
        {err && <p style={{ color: "#ff8a8a" }}>{err}</p>}
        {items.length === 0 && !err && <p style={muted}>No requests yet.</p>}
        {canApprove && (
          <input style={{ ...input, marginBottom: 10 }} placeholder="Reason for rejecting the request" value={reason}
                 onChange={(e) => setReason(e.target.value)} />
        )}
        {items.map((a) => {
          const iacLedger = a.binding?.route === "iac_apply";
          const open = a.status === "pending" || a.status === "approved";
          const iVoted = a.approvals.includes(me.username);
          return (
            <div id={a.id} key={a.id} style={{ padding: 14, marginBottom: 12, borderRadius: 10, border: "1px solid #232c4d", background: "#0e1428" }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <span style={badge(STATUS_COLOR[a.status] ?? "gray")}>{iacLedger && a.status === "executed" ? "Validated" : a.status}</span>
                <span style={badge(a.environment === "production" ? "red" : "gray")}>{a.environment}</span>
                <span style={muted}>by <b>{a.requested_by}</b></span>
                <span style={muted}>approvals {a.approvals.length}/{a.required_approvals}{a.approvals.length ? ` (${a.approvals.join(", ")})` : ""}</span>
                {!a.hash_ok && <span style={badge("red")}>CONTENT HASH MISMATCH</span>}
              </div>
              <p style={{ ...mono, ...muted, margin: "8px 0 4px" }}>hash {a.action_hash.slice(0, 16)}… · expires {fmtTime(a.expires_at)}</p>
              <pre style={{ ...mono, margin: "6px 0", whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
                {a.argv_preview.map((v) => v.join(" ")).join("\n") || JSON.stringify(a.actions)}
              </pre>
              {a.binding && <details open><summary>{iacLedger ? "IaC plan metadata" : `Cluster ${a.binding.cluster_id} · Bound approval payload`}</summary><pre style={{...mono,whiteSpace:"pre-wrap",maxHeight:400,overflow:"auto"}}>{JSON.stringify(a.binding,null,2)}</pre></details>}
              {a.binding && !iacLedger && <button style={btn} onClick={async()=>{const r=await apiFetch(`/api/executions/${a.id}`);setMsgs(m=>({...m,[a.id]:r.status===200?JSON.stringify(r.body):errorText(r.status,r.body)}));}}>View execution result</button>}
              {canApprove && a.status==="executed" && a.binding && !a.binding.route && <RollbackAttachment forwardId={a.id}/> }
              {a.decided_reason && <p style={muted}>Reason: {a.decided_reason} ({a.decided_by})</p>}
              {a.status === "executed" && (
                <p style={{ color: "#7ee2a0", margin: "6px 0" }}>
                  Single-use approval consumed at {fmtTime(a.executed_at)}. {iacLedger ? "Cloud apply is unavailable." : a.binding ? "Check the execution result for the outcome." : "Legacy requests validate arguments only."}
                </p>
              )}
              {execArgv[a.id] && (
                <pre style={{ ...mono, margin: "6px 0", whiteSpace: "pre-wrap" }}>
                  {"Validated arguments:\n" + execArgv[a.id].map((v) => v.join(" ")).join("\n")}
                </pre>
              )}
              <div style={{ marginTop: 8 }}>
                {canApprove && a.status === "pending" && !iVoted && a.requested_by !== me.username && (
                  <button style={btnPrimary} onClick={() => act(a, "approve")}>Approve</button>
                )}
                {canApprove && !iacLedger && a.status === "approved" && (a.binding?.route!=="runbook_save" || me.role==="admin") && (
                  <button style={btnPrimary} onClick={() => act(a, "execute")}>{a.binding?.route==="runbook_save"?"Apply approved runbook change":a.binding?.route==="gitops_pr"?"Open approved GitOps PR":a.binding ? "Execute trong Sandbox" : "Validate legacy request"}</button>
                )}
                {open && (canApprove || (canCreate && a.requested_by === me.username)) &&
                  <button style={btnDanger} onClick={() => act(a, "reject")}>Reject or cancel</button>}
                {a.requested_by === me.username && a.status === "pending" && (
                  <span style={muted}>Another user must approve your request.</span>
                )}
              </div>
              {msgs[a.id] && <p style={{ margin: "6px 0 0", color: msgs[a.id].includes("succeeded") ? "#7ee2a0" : "#ff8a8a" }}>{msgs[a.id]}</p>}
            </div>
          );
        })}
        <button style={btn} onClick={() => load()}>Refresh</button>
      </section>
    </>
  );
}

export default function Page() {
  return (
    <main style={{ maxWidth: 900, margin: "32px auto", padding: "0 24px" }}>
      <h1 style={{ marginBottom: 4 }}>Action approvals</h1>
      <p style={{ ...muted, marginTop: 0 }}>
        Write actions require approval tied to the request content. Requests from Clusters include previews and run through Temporal and the sandbox. Legacy requests validate command arguments.
      </p>
      <Gate min="viewer">{(me) => <ApprovalsView me={me} />}</Gate>
    </main>
  );
}
