"use client";

import { t } from "../../lib/i18n";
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
      setError(e instanceof Error ? e.message : t("Could not load the decisions overview."));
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
          <div className="ops-eyebrow">{t("AIOps · DECISIONS & ANALYSES")}</div>
          <h1>{t("Operational decisions")}</h1>
          <p>{t("Review AI findings, approvals, and watchdog results for the resources you can access.")}</p>
        </div>
        <button className="ops-button" disabled={busy} onClick={() => void load()}>
          {busy ? t("Loading…") : t("Refresh")}
        </button>
      </header>
      {error && <div className="ops-callout" role="alert">{error}</div>}
      {s && (
        <div className="now-metrics">
          <article className="now-metric">
            <div className="ops-eyebrow">{t("Incidents & RCA")}</div>
            <strong>{s.rca_completed} / {s.incidents_total}</strong>
            <small>{s.rca_failed}{" "}{t("failed analyses")}</small>
          </article>
          <article className="now-metric">
            <div className="ops-eyebrow">{t("Pending approvals")}</div>
            <strong>{s.approvals_pending}</strong>
            <small>{s.approvals_approved}{" "}{t("approved ·")}{" "}{s.approvals_rejected}{" "}{t("rejected")}</small>
          </article>
          <article className="now-metric">
            <div className="ops-eyebrow">{t("Single-use executions")}</div>
            <strong>{s.approvals_executed}</strong>
            <small>{t("SHA-256 binding · 10-minute expiry")}</small>
          </article>
          <article className="now-metric">
            <div className="ops-eyebrow">{t("Watchdog results")}</div>
            <strong>{s.executions_healthy}{" "}{t("healthy")}</strong>
            <small>{s.executions_degraded}{" "}{t("need review or rollback")}</small>
          </article>
        </div>
      )}
      {data && (
        <div className="explorer-layout">
          <section className="ops-panel">
            <h2>{t("Latest RCA findings")}</h2>
            {!data.incidents.length && <p className="ops-copy">{t("No incidents in your scope.")}</p>}
            {data.incidents.map((inc) => (
              <article key={inc.id} className="ops-callout" style={{ marginBottom: "0.75rem" }}>
                <div className="ops-eyebrow">{inc.cluster_id} / {inc.namespace} · {inc.severity}</div>
                <h3>
                  <a className="ops-link" href={`/incidents#${inc.id}`}>{inc.pod}</a>
                </h3>
                <p className="ops-subtle">{t("Signals:")}{" "}{inc.signals.join(" · ")}{" "}{t("· RCA:")}{" "}{inc.analysis_status}{" "}{t("· Observation:")}{" "}{inc.observation_state}</p>
                {inc.root_cause ? (
                  <p>
                    <strong>{t("Root cause:")}</strong> {inc.root_cause}{" "}
                    {inc.confidence !== null && <small>{t("(Confidence:")}{" "}{(inc.confidence * 100).toFixed(0)}{t("% · Proposals:")}{" "}{inc.proposed_actions_count})</small>}
                  </p>
                ) : (
                  <p className="ops-subtle">{t("No actionable RCA findings.")}</p>
                )}
              </article>
            ))}
          </section>
          <section className="ops-panel">
            <h2>{t("Approvals and executions")}</h2>
            {!data.decisions.length && <p className="ops-copy">{t("No proposals or approvals in your scope.")}</p>}
            {data.decisions.map((dec) => (
              <article key={dec.approval_id} className="ops-callout" style={{ marginBottom: "0.75rem" }}>
                <div className="ops-eyebrow">
                  {dec.cluster_id ?? "global"} / {dec.namespace ?? "-"} · {dec.route} · {dec.environment}
                </div>
                <h3>
                  <a className="ops-link" href="/approvals">{dec.action_summary || dec.approval_id.slice(0, 8)}</a>
                </h3>
                <p>
                  {t("Status:")}{" "}<strong>{t(`status:${dec.status}`)}</strong>{" "}{t("· Requested by")}{" "}<code>{dec.requested_by}</code>{" "}{t("· Approvals:")}{" "}{dec.approvals.length}/{dec.required_approvals}
                </p>
                <p className="ops-subtle">
                  {t("Execution:")}{" "}{dec.execution_state}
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
