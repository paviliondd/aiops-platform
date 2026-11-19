import { evidenceGaps, rcaSummary } from "../../lib/incident-rca";

type Props = {
  plan: unknown;
  evidence: unknown;
  status: string;
  onViewEvidence: () => void;
};

const pending: Record<string, string> = {
  running: "Analysis is in progress. Reopen the incident to check for results.",
  failed: "Analysis failed. Review the collected evidence before retrying.",
  not_started: "Open Clusters & logs to run an analysis when the AI gateway is available.",
};

export default function RcaSummary({ plan, evidence, status, onViewEvidence }: Props) {
  const summary = rcaSummary(plan);
  const gaps = evidenceGaps(evidence);

  return <section className="incident-rca" aria-labelledby="incident-rca-heading">
    <h3 id="incident-rca-heading">AI root cause analysis</h3>
    {summary ? <>
      {summary.cause && <p className="incident-rca-cause">{summary.cause}</p>}
      {summary.explanation && <p className="ops-copy incident-rca-text">{summary.explanation}</p>}
      <dl className="explorer-facts">
        <div><dt>Model confidence</dt><dd>{summary.confidence === null ? "Unavailable" : `${summary.confidence}%`}</dd></div>
        <div><dt>Suggested changes</dt><dd>{summary.actionCount ?? "Unavailable"}</dd></div>
      </dl>
    </> : <p className="ops-copy">{pending[status] ?? "No analysis summary is available."}</p>}
    {gaps.length > 0 && <div className="ops-callout">
      <strong>Evidence gaps in this snapshot</strong>
      <ul>{gaps.map(gap => <li key={gap}>{gap}</li>)}</ul>
    </div>}
    <button type="button" className="ops-button" onClick={onViewEvidence}>Review collected evidence</button>
    {plan != null && <details className="incident-rca-json">
      <summary>View analysis JSON</summary>
      <pre className="ops-code incident-rca-text">{JSON.stringify(plan, null, 2)}</pre>
    </details>}
  </section>;
}
