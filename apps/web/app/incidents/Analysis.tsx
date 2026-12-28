"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { pick, t, type Localized } from "../../lib/i18n";
import { evidenceGaps, rcaSummary } from "../../lib/incident-rca";

export type Finding = { rule: string; category: string; weight: number; title: Localized; cause: Localized; facts?: Record<string, unknown>; steps: { title: Localized; risk: string }[] };
export type Diagnosis = { findings: Finding[]; checks?: { label: Localized | string; command: string }[] };
export type Plan = {
  root_cause: string; explanation: string; confidence: number; category?: string; actions?: unknown[];
  evidence?: { source: string; quote: string; verified?: boolean }[];
  remediation?: { title: string; detail: string; risk: string; verify?: string; rollback?: string }[];
  prevention?: string[]; missing_data?: string[]; rejected?: boolean;
};

function label(value: Localized | string): string { return typeof value === "string" ? value : pick(value); }

function facts(value: Record<string, unknown> | undefined): string[] {
  return Object.entries(value ?? {}).map(([k, v]) => `${t(`fact:${k}`)}: ${typeof v === "string" ? v : JSON.stringify(v)}`);
}

/** Rule-based diagnosis. Always available, also without an AI provider. */
export function RuleDiagnosis({ diagnosis, secondary = false }: { diagnosis: Diagnosis | null | undefined; secondary?: boolean }) {
  const [first, ...others] = diagnosis?.findings ?? [];
  if (!first) return secondary ? null : <p className="ops-copy">{t("The built-in rules found no known cause. Review the evidence or run an AI analysis.")}</p>;
  const body = <>
    <p className="incident-rca-cause">{pick(first.title)}</p>
    <p className="ops-copy">{pick(first.cause)}</p>
    {facts(first.facts).length > 0 && <ul className="ui-facts">{facts(first.facts).map(f => <li key={f}>{f}</li>)}</ul>}
    <h4>{t("What to do")}</h4>
    <ol className="ui-steps">{first.steps.map(step => <li key={step.title.en}>{pick(step.title)} <span className="ui-risk">{t(`risk:${step.risk}`)}</span></li>)}</ol>
    {others.length > 0 && <><h4>{t("Also possible")}</h4><ul className="ui-facts">{others.map(o => <li key={o.rule}><b>{pick(o.title)}.</b> {pick(o.cause)}</li>)}</ul></>}
  </>;
  return secondary ? <details><summary>{t("Compare with the rule-based diagnosis")}: {pick(first.title)}</summary>{body}</details>
    : <section><h3>{t("Diagnosis from built-in rules")}</h3>{body}</section>;
}

export function Checks({ diagnosis }: { diagnosis: Diagnosis | null | undefined }) {
  if (!diagnosis?.checks?.length) return null;
  return <details><summary>{t("Read-only commands to check it yourself")}</summary>
    {diagnosis.checks.map(c => <div key={c.command}><p className="ops-subtle">{label(c.label)}</p><pre className="ops-code">{c.command}</pre></div>)}</details>;
}

export function AiPlan({ plan, evidence }: { plan: Plan; evidence?: unknown }) {
  // Plans saved by older versions may lack fields, so read the headline through the tolerant parser.
  const summary = rcaSummary(plan), quotes = plan.evidence ?? [], missing = [...evidenceGaps(evidence), ...(plan.missing_data ?? [])];
  if (plan.rejected) return <section className="rejected"><h3>{t("AI conclusion dropped")}</h3>
    <p>{t("None of the evidence it named exists in the collected data, so it is not used and cannot lead to a change.")}</p>
    <details><summary>{t("Show what it said")}</summary><p className="ops-copy incident-rca-text">{summary?.cause}</p></details></section>;
  return <section>
    <h3>{t("AI conclusion")}</h3>
    {summary?.cause && <p className="incident-rca-cause">{summary.cause}</p>}
    <p className="ops-subtle">{t("Model confidence")}: {summary?.confidence === null || summary === null ? "—" : `${summary.confidence}%`}{plan.category ? ` · ${t(`category:${plan.category}`)}` : ""}</p>
    {summary?.explanation && <p className="ops-copy incident-rca-text">{summary.explanation}</p>}
    {(plan.remediation?.length ?? 0) > 0 && <><h4>{t("What to do")}</h4><ol className="ui-steps">{plan.remediation!.map((step, i) => <li key={i}>
      <b>{step.title}</b> <span className="ui-risk">{t(`risk:${step.risk}`)}</span><p>{step.detail}</p>
      {step.verify && <p><i>{t("Check afterwards")}:</i> {step.verify}</p>}{step.rollback && <p><i>{t("If it goes wrong")}:</i> {step.rollback}</p>}</li>)}</ol></>}
    {quotes.length > 0 && <><h4>{t("Evidence it relied on")}</h4>{quotes.map((q, i) => <blockquote className="ui-quote" key={i}>
      <code>{q.quote}</code><small>{t(`source:${q.source}`)} · {q.verified ? <span className="coverage-ok">✓ {t("Found in the collected evidence")}</span>
        : <span className="coverage-missing">! {t("Not found in the evidence. Do not rely on this quote.")}</span>}</small></blockquote>)}</>}
    {missing.length > 0 && <><h4>{t("Missing information")}</h4><ul className="ui-facts">{missing.map(m => <li key={m}>{m}</li>)}</ul></>}
    {(plan.prevention?.length ?? 0) > 0 && <><h4>{t("Prevent it next time")}</h4><ul className="ui-facts">{plan.prevention!.map(p => <li key={p}>{p}</li>)}</ul></>}
  </section>;
}

type Answer = { answer: string; cited_evidence: string[]; insufficient_evidence: boolean; missing_telemetry: string[] };

export function AskAi({ incidentId }: { incidentId: string }) {
  const [question, setQuestion] = useState(""), [busy, setBusy] = useState(false), [answer, setAnswer] = useState<Answer | null>(null), [error, setError] = useState("");
  async function ask(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError(""); setAnswer(null);
    try { setAnswer(await postJson<Answer>(`/api/incidents/${incidentId}/ask`, { question })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  }
  return <details><summary>{t("Ask AI about this incident")}</summary>
    <form className="ui-form" onSubmit={ask}>
      <label>{t("Question")}<input value={question} minLength={3} maxLength={500} required disabled={busy} placeholder={t("Which log line explains why the container restarted?")} onChange={e => setQuestion(e.target.value)} /></label>
      <button className="ui-button" disabled={busy || question.trim().length < 3}>{busy ? t("Reading the evidence…") : t("Ask")}</button>
    </form>
    {error && <p className="ui-error" role="alert">{error}</p>}
    {answer && <div className="ops-callout"><p>{answer.answer}</p><small>{t("Based on")}: {answer.cited_evidence.length ? answer.cited_evidence.map(s => t(`source:${s}`)).join(", ") : t("no evidence")}
      {answer.insufficient_evidence ? ` · ${t("The evidence is not enough for a firm answer.")}` : ""}{answer.missing_telemetry.length ? ` · ${t("Missing")}: ${answer.missing_telemetry.join("; ")}` : ""}</small></div>}
  </details>;
}
