"use client";

import { useEffect, useState } from "react";
import Gate from "../Gate";
import { apiFetch, errorText } from "../../lib/auth";

type Summary = {
  incidents_total: number;
  rca_completed: number;
  rca_failed: number;
  approvals_pending: number;
  approvals_approved: number;
  approvals_executed: number;
  approvals_rejected: number;
  executions_healthy: number;
  executions_degraded: number;
};

type IncidentCard = {
  id: string;
  cluster_id: string;
  namespace: string;
  pod: string;
  severity: string;
  signals: string[];
  analysis_status: string;
  observation_state: string;
  root_cause: string | null;
  confidence: number | null;
  proposed_actions_count: number;
  last_seen: string | null;
};

type DecisionItem = {
  approval_id: string;
  incident_id: string | null;
  cluster_id: string | null;
  namespace: string | null;
  route: string;
  environment: string;
  status: string;
  requested_by: string;
  approvals: string[];
  required_approvals: number;
  created_at: string | null;
  executed_at: string | null;
  action_summary: string;
  execution_state: string;
  watchdog_verdict: string | null;
};

type Overview = {
  summary: Summary;
  incidents: IncidentCard[];
  decisions: DecisionItem[];
};

function DecisionsView() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    setError("");
    try {
      const r = await apiFetch("/api/decisions?limit=50");
      if (r.status !== 200) throw new Error(errorText(r.status, r.body));
      setData(r.body as Overview);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không tải được tổng quan quyết định.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const s = data?.summary;
  return (
    <>
      <header className="ops-heading">
        <div>
          <div className="ops-eyebrow">AIOps · DECISIONS & ANALYSES</div>
          <h1>Chuỗi bằng chứng → RCA → Phê duyệt → Thực thi</h1>
          <p>Theo dõi tập trung kết quả phân tích AI, trạng thái phê duyệt có ràng buộc SHA-256 và đánh giá hậu kiểm Watchdog trong phạm vi được cấp quyền.</p>
        </div>
        <button className="ops-button" disabled={busy} onClick={() => void load()}>
          {busy ? "Đang tải…" : "Làm mới"}
        </button>
      </header>
      {error && <div className="ops-callout" role="alert">{error}</div>}
      {s && (
        <div className="now-metrics">
          <article className="now-metric">
            <div className="ops-eyebrow">Incidents & RCA</div>
            <strong>{s.rca_completed} / {s.incidents_total}</strong>
            <small>{s.rca_failed} phân tích lỗi cần kiểm tra</small>
          </article>
          <article className="now-metric">
            <div className="ops-eyebrow">Approvals chờ duyệt</div>
            <strong>{s.approvals_pending}</strong>
            <small>{s.approvals_approved} đã duyệt · {s.approvals_rejected} từ chối</small>
          </article>
          <article className="now-metric">
            <div className="ops-eyebrow">Thực thi một lần</div>
            <strong>{s.approvals_executed}</strong>
            <small>Ràng buộc SHA-256 & 10 phút TTL</small>
          </article>
          <article className="now-metric">
            <div className="ops-eyebrow">Hậu kiểm Watchdog</div>
            <strong>{s.executions_healthy} khỏe</strong>
            <small>{s.executions_degraded} cần xem xét / rollback</small>
          </article>
        </div>
      )}
      {data && (
        <div className="explorer-layout">
          <section className="ops-panel">
            <h2>Kết quả phân tích RCA gần nhất</h2>
            {!data.incidents.length && <p className="ops-copy">Chưa có incident trong phạm vi được phép.</p>}
            {data.incidents.map((inc) => (
              <article key={inc.id} className="ops-callout" style={{ marginBottom: "0.75rem" }}>
                <div className="ops-eyebrow">{inc.cluster_id} / {inc.namespace} · {inc.severity}</div>
                <h3>
                  <a className="ops-link" href={`/incidents#${inc.id}`}>{inc.pod}</a>
                </h3>
                <p className="ops-subtle">Signals: {inc.signals.join(" · ")} · RCA: {inc.analysis_status} · Quan sát: {inc.observation_state}</p>
                {inc.root_cause ? (
                  <p>
                    <strong>Root cause:</strong> {inc.root_cause}{" "}
                    {inc.confidence !== null && <small>(Confidence: {(inc.confidence * 100).toFixed(0)}% · Đề xuất: {inc.proposed_actions_count})</small>}
                  </p>
                ) : (
                  <p className="ops-subtle">Chưa có kết luận RCA hoặc chỉ chẩn đoán.</p>
                )}
              </article>
            ))}
          </section>
          <section className="ops-panel">
            <h2>Quyết định phê duyệt & thực thi</h2>
            {!data.decisions.length && <p className="ops-copy">Chưa có đề xuất hoặc phê duyệt trong phạm vi được phép.</p>}
            {data.decisions.map((dec) => (
              <article key={dec.approval_id} className="ops-callout" style={{ marginBottom: "0.75rem" }}>
                <div className="ops-eyebrow">
                  {dec.cluster_id ?? "global"} / {dec.namespace ?? "-"} · {dec.route} · {dec.environment}
                </div>
                <h3>
                  <a className="ops-link" href="/approvals">{dec.action_summary || dec.approval_id.slice(0, 8)}</a>
                </h3>
                <p>
                  Trạng thái: <strong>{dec.status}</strong> · Yêu cầu bởi <code>{dec.requested_by}</code> · Duyệt: {dec.approvals.length}/{dec.required_approvals}
                </p>
                <p className="ops-subtle">
                  Thực thi: {dec.execution_state}
                  {dec.watchdog_verdict ? ` · Watchdog: ${dec.watchdog_verdict}` : ""}
                  {dec.incident_id ? ` · Incident: ${dec.incident_id.slice(0, 8)}` : ""}
                </p>
              </article>
            ))}
          </section>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <main className="ops-workspace">
      <Gate min="viewer">{() => <DecisionsView />}</Gate>
    </main>
  );
}
