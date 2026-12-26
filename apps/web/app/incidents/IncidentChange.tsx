"use client";

import { t } from "../../lib/i18n";
import { useEffect, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";

type Action = { type: string; kind: string; namespace: string; name: string; to_revision?: number; replicas?: number };
type Target = Omit<Action, "type"> & { id: string; cluster_id: string };
type Incident = { id: string; cluster_id: string; namespace: string; evidence: unknown; plan: unknown; diagnosis: unknown };
type Proposal = { id: string; binding?: { preview?: unknown } };

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? value as Record<string, unknown> : {};
}

function describe(action: Action): string {
  const name = action.name;
  if (action.type === "rollout_undo") return action.to_revision ? t("Roll {name} back to revision {n}", { name, n: action.to_revision }) : t("Roll {name} back to the previous revision", { name });
  if (action.type === "rollout_restart") return t("Restart {name}", { name });
  if (action.type === "scale") return t("Set {name} to {n} replicas", { name, n: action.replicas ?? 0 });
  return t("Change CPU or memory of {name}", { name });
}

export default function IncidentChange({ incident }: { incident: Incident }) {
  const [selected, setSelected] = useState(0);
  const [targets, setTargets] = useState<Target[]>([]);
  const [targetId, setTargetId] = useState("");
  const [targetsError, setTargetsError] = useState("");
  const [loadingTargets, setLoadingTargets] = useState(true);
  const [busy, setBusy] = useState(false);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [error, setError] = useState("");

  const evidence = record(incident.evidence);
  const owner = record(evidence.owner);
  const workload = record(owner.workload);
  // The AI plan comes first. Without one, the built-in rules may still know a safe action.
  const planned = record(incident.plan).actions, ruled = record(incident.diagnosis).actions;
  const proposed = Array.isArray(planned) && planned.length ? planned : ruled;
  const actions = Array.isArray(proposed) ? proposed.filter((candidate): candidate is Action => {
    const action = record(candidate);
    return typeof action.type === "string" && typeof action.kind === "string" && typeof action.name === "string"
      && action.namespace === incident.namespace
      && owner.status === "available" && typeof workload.uid === "string" && workload.uid.length > 0
      && action.kind === workload.kind && action.name === workload.name;
  }) : [];
  const action = actions[selected];
  const gitops = Array.isArray(evidence.gitops) && evidence.gitops.length > 0;
  const matching = targets.filter((target) => target.cluster_id === incident.cluster_id &&
    target.namespace === action?.namespace && target.kind === action?.kind && target.name === action?.name);
  const target = matching.length === 1 ? matching[0] : matching.find((item) => item.id === targetId);
  const canProposePr = action?.type === "scale" || action?.type === "patch_resource";

  useEffect(() => {
    let active = true;
    apiFetch("/api/gitops/targets").then((response) => {
      if (!active) return;
      if (response.status !== 200) throw new Error(errorText(response.status, response.body));
      setTargets((response.body as { items: Target[] }).items);
    }).catch(() => {
      if (active) setTargetsError(t("Could not load GitOps targets."));
    }).finally(() => {
      if (active) setLoadingTargets(false);
    });
    return () => { active = false; };
  }, []);

  async function propose(route: "hotfix" | "gitops") {
    if (busy || !action || (route === "hotfix" && gitops) || (route === "gitops" && (!target || !canProposePr))) return;
    setBusy(true);
    setError("");
    setProposal(null);
    try {
      const response = await apiFetch(route === "hotfix"
        ? `/api/clusters/${encodeURIComponent(incident.cluster_id)}/proposals`
        : `/api/gitops/targets/${encodeURIComponent(target!.id)}/proposals`, "POST", {
        incident_id: incident.id, action,
      });
      if (response.status !== 201) throw new Error(errorText(response.status, response.body));
      setProposal(response.body as Proposal);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Could not create the approval request."));
    } finally {
      setBusy(false);
    }
  }

  if (!action) return <p className="ops-subtle">{t("There is no change to run for this incident yet. Follow the steps above.")}</p>;

  return <section aria-label={t("Proposed remediation")}>
    <h3>{t("Proposed remediation")}</h3>
    <div className="ops-filters">
      <label>{t("Change")}{" "}<select value={selected} disabled={busy} onChange={(event) => {
        setSelected(Number(event.target.value));
        setTargetId("");
        setProposal(null);
        setError("");
      }}>{actions.map((item, index) => <option key={index} value={index}>{describe(item)}</option>)}</select></label>
      {matching.length > 1 && <label>{t("Target GitOps")}{" "}<select value={targetId} disabled={busy}
        onChange={(event) => setTargetId(event.target.value)}>
        <option value="">{t("Select a target")}</option>
        {matching.map((item) => <option key={item.id} value={item.id}>{item.id}</option>)}
      </select></label>}
    </div>
    {gitops && <p className="ops-callout">{t("GitOps manages this workload. Preview the change as a pull request.")}</p>}
    {targetsError && <p role="status" className="ops-subtle">{targetsError}</p>}
    {gitops && !loadingTargets && !targetsError && canProposePr && !matching.length &&
      <p className="ops-subtle">{t("No GitOps target matches this workload and namespace.")}</p>}
    <div className="ops-filters">
      <button className="ops-button" disabled={busy || gitops} onClick={() => propose("hotfix")}>{t("Preview and request approval")}</button>
      {matching.length > 0 && <button className="ui-button" disabled={busy || !target || !canProposePr} onClick={() => propose("gitops")}>{t("Preview GitOps PR")}</button>}
    </div>
    {busy && <p role="status">{t("Preparing preview and approval request…")}</p>}
    {error && <p className="ops-callout" role="alert">{error}</p>}
    {proposal && <>
      <p role="status">{t("Preview ready. Another user must review the request.")}</p>
      {proposal.binding?.preview !== undefined && <pre className="ops-code" style={{ whiteSpace: "pre-wrap", maxHeight: 360, overflow: "auto" }}>
        {JSON.stringify(proposal.binding.preview, null, 2)}
      </pre>}
      <a className="ops-link" href={`/approvals#${encodeURIComponent(proposal.id)}`}>{t("Open approval request ↗")}</a>
    </>}
  </section>;
}
