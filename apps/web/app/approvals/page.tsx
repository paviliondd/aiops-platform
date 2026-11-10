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
const HELP = `Các loại hành động hợp lệ:
- rollout_restart: {type, kind, namespace, name}
- scale: {type, kind, namespace, name, replicas (0..100)}
- rollout_undo: {type, kind, namespace, name, to_revision?}
- patch_resource: {type, kind, namespace, name, patch:{spec:{template:{spec:{containers:[{name, resources:{limits:{memory:"512Mi"}}}]}}}}}
Không có trường lệnh shell. Secret/Namespace/PersistentVolume và namespace hệ thống (kube-system...) bị OPA từ chối.`;

const STATUS_COLOR: Record<string, "green" | "red" | "yellow" | "blue" | "gray"> = {
  pending: "yellow", approved: "green", executed: "blue", rejected: "red", expired: "gray", cancelled: "gray",
};

function RollbackAttachment({forwardId}:{forwardId:string}) {
  const [id,setId]=useState("");const [hash,setHash]=useState("");const [message,setMessage]=useState("");
  return <details><summary>Gắn approval hoàn tác vào watchdog</summary><p style={muted}>Sau khi forward thành công, tạo preview inverse chính xác và nhờ người khác duyệt. Gắn trong khoảng chờ watchdog 3 phút; không cấp quyền rollback ngầm.</p><label>Inverse approval ID<input style={input} value={id} onChange={e=>setId(e.target.value)}/></label><label>Inverse action hash<input style={input} value={hash} onChange={e=>setHash(e.target.value)}/></label><button style={btn} disabled={!id||! /^[a-f0-9]{64}$/.test(hash)} onClick={async()=>{const r=await apiFetch(`/api/executions/${forwardId}/rollback-approval`,"POST",{rollback_approval_id:id,expected_hash:hash});setMessage(r.status===202?"Đã gửi approval tới workflow. Xem kết quả execution để xác nhận quyết định watchdog.":errorText(r.status,r.body));}}>Gắn approval hoàn tác</button><p role="status">{message}</p></details>;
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
    load().catch(() => setErr("Không gọi được API"));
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
      return setCreateMsg("JSON không hợp lệ");
    }
    const r = await apiFetch("/api/approvals", "POST", { environment: env, actions });
    setCreateMsg(r.status === 201 ? "Đã tạo yêu cầu, chờ người duyệt." : errorText(r.status, r.body));
    if (r.status === 201) load();
  }

  async function act(a: Approval, what: "approve" | "reject" | "execute") {
    const body = what === "reject" ? { reason } : what === "execute" ? { expected_hash: a.action_hash } : undefined;
    const endpoint = what === "execute" && a.binding ? (a.binding.route==="runbook_save"?`/api/runbooks/executions/${a.id}`:a.binding.route==="gitops_pr"?`/api/gitops/executions/${a.id}`:`/api/executions/${a.id}`) : `/api/approvals/${a.id}/${what}`;
    const r = await apiFetch(endpoint, "POST", body ?? {});
    setMsgs((m) => ({ ...m, [a.id]: (r.status === 200 || r.status === 202) ? `${what}: ${r.status === 202 ? "đã xếp hàng; chưa xác nhận chạy thành công" : "thành công"}` : errorText(r.status, r.body) }));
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
        <h2 style={h2}>Tạo yêu cầu hành động (operator trở lên)</h2>
        <p style={{ ...muted, marginTop: 0 }}>
          Hành động chỉ chạy sau khi người KHÁC bạn duyệt. Production cần 2 người duyệt. Hết hạn sau 10 phút.
        </p>
        <label style={muted}>Môi trường: </label>
        <select style={{ ...input, width: "auto", marginBottom: 10 }} value={env} onChange={(e) => setEnv(e.target.value)}>
          <option>dev</option><option>staging</option><option>production</option>
        </select>
        <textarea style={{ ...input, ...mono, minHeight: 130 }} value={json} onChange={(e) => setJson(e.target.value)} />
        <details style={{ marginTop: 8 }}>
          <summary style={{ cursor: "pointer", ...muted }}>Mẫu hành động hợp lệ</summary>
          <pre style={{ ...mono, whiteSpace: "pre-wrap" }}>{HELP}</pre>
        </details>
        <button style={{ ...btnPrimary, marginTop: 10 }} onClick={create}>Gửi yêu cầu</button>
        {createMsg && <p style={{ color: createMsg.startsWith("Đã") ? "#7ee2a0" : "#ff8a8a" }}>{createMsg}</p>}
      </section>}

      <section style={card}>
        <h2 style={h2}>Yêu cầu gần đây</h2>
        {err && <p style={{ color: "#ff8a8a" }}>{err}</p>}
        {items.length === 0 && !err && <p style={muted}>Chưa có yêu cầu nào.</p>}
        {canApprove && (
          <input style={{ ...input, marginBottom: 10 }} placeholder="Lý do (dùng khi bấm Từ chối)" value={reason}
                 onChange={(e) => setReason(e.target.value)} />
        )}
        {items.map((a) => {
          const open = a.status === "pending" || a.status === "approved";
          const iVoted = a.approvals.includes(me.username);
          return (
            <div id={a.id} key={a.id} style={{ padding: 14, marginBottom: 12, borderRadius: 10, border: "1px solid #232c4d", background: "#0e1428" }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <span style={badge(STATUS_COLOR[a.status] ?? "gray")}>{a.status}</span>
                <span style={badge(a.environment === "production" ? "red" : "gray")}>{a.environment}</span>
                <span style={muted}>bởi <b>{a.requested_by}</b></span>
                <span style={muted}>duyệt {a.approvals.length}/{a.required_approvals}{a.approvals.length ? ` (${a.approvals.join(", ")})` : ""}</span>
                {!a.hash_ok && <span style={badge("red")}>NỘI DUNG KHÔNG KHỚP HASH</span>}
              </div>
              <p style={{ ...mono, ...muted, margin: "8px 0 4px" }}>hash {a.action_hash.slice(0, 16)}… · hết hạn {fmtTime(a.expires_at)}</p>
              <pre style={{ ...mono, margin: "6px 0", whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
                {a.argv_preview.map((v) => v.join(" ")).join("\n") || JSON.stringify(a.actions)}
              </pre>
              {a.binding && <details open><summary>Cluster {a.binding.cluster_id} · Nội dung gắn approval</summary><pre style={{...mono,whiteSpace:"pre-wrap",maxHeight:400,overflow:"auto"}}>{JSON.stringify(a.binding,null,2)}</pre></details>}
              {a.binding && <button style={btn} onClick={async()=>{const r=await apiFetch(`/api/executions/${a.id}`);setMsgs(m=>({...m,[a.id]:r.status===200?JSON.stringify(r.body):errorText(r.status,r.body)}));}}>Xem kết quả execution</button>}
              {canApprove && a.status==="executed" && a.binding && !a.binding.route && <RollbackAttachment forwardId={a.id}/> }
              {a.decided_reason && <p style={muted}>Lý do: {a.decided_reason} ({a.decided_by})</p>}
              {a.status === "executed" && (
                <p style={{ color: "#7ee2a0", margin: "6px 0" }}>
                  Đã dùng quyền thực thi 1 lần lúc {fmtTime(a.executed_at)}. {a.binding ? "Xem kết quả execution để xác nhận thành công/thất bại/unknown." : "Yêu cầu legacy chỉ xác thực argv, không chạy thật."}
                </p>
              )}
              {execArgv[a.id] && (
                <pre style={{ ...mono, margin: "6px 0", whiteSpace: "pre-wrap" }}>
                  {"Lệnh đã xác thực:\n" + execArgv[a.id].map((v) => v.join(" ")).join("\n")}
                </pre>
              )}
              <div style={{ marginTop: 8 }}>
                {canApprove && a.status === "pending" && !iVoted && a.requested_by !== me.username && (
                  <button style={btnPrimary} onClick={() => act(a, "approve")}>Approve</button>
                )}
                {canApprove && a.status === "approved" && (a.binding?.route!=="runbook_save" || me.role==="admin") && (
                  <button style={btnPrimary} onClick={() => act(a, "execute")}>{a.binding?.route==="runbook_save"?"Thực hiện quản lý runbook đã duyệt":a.binding?.route==="gitops_pr"?"Tạo GitOps PR đã duyệt":a.binding ? "Execute trong Sandbox" : "Validate legacy (không chạy thật)"}</button>
                )}
                {open && (canApprove || (canCreate && a.requested_by === me.username)) &&
                  <button style={btnDanger} onClick={() => act(a, "reject")}>Từ chối / Hủy</button>}
                {a.requested_by === me.username && a.status === "pending" && (
                  <span style={muted}>Bạn là người yêu cầu nên không thể tự duyệt.</span>
                )}
              </div>
              {msgs[a.id] && <p style={{ margin: "6px 0 0", color: msgs[a.id].includes("thành công") ? "#7ee2a0" : "#ff8a8a" }}>{msgs[a.id]}</p>}
            </div>
          );
        })}
        <button style={btn} onClick={() => load()}>Làm mới</button>
      </section>
    </>
  );
}

export default function Page() {
  return (
    <main style={{ maxWidth: 900, margin: "32px auto", padding: "0 24px" }}>
      <h1 style={{ marginBottom: 4 }}>Phê duyệt hành động</h1>
      <p style={{ ...muted, marginTop: 0 }}>
        Mọi hành động ghi đều cần Admin/Approver duyệt. Phê duyệt gắn với hash nội dung: sửa nội dung thì không chạy được.
        Yêu cầu từ Clusters có preview và thực thi qua Temporal/Sandbox. Yêu cầu legacy chỉ xác thực argv.
      </p>
      <Gate min="viewer">{(me) => <ApprovalsView me={me} />}</Gate>
    </main>
  );
}
