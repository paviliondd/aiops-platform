import { t } from "./i18n";

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

export function rcaSummary(plan: unknown) {
  const source = record(plan);
  if (!source) return null;

  const cause = text(source.root_cause);
  const explanation = text(source.explanation);
  if (!cause && !explanation) return null;

  const score = source.confidence;
  return {
    cause,
    explanation,
    confidence: typeof score === "number" && Number.isFinite(score) && score >= 0 && score <= 1
      ? Math.round(score * 100)
      : null,
    actionCount: Array.isArray(source.actions) ? source.actions.length : null,
  };
}

export function evidenceGaps(evidence: unknown): string[] {
  const snapshot = record(evidence);
  if (!snapshot) return [];

  const gaps: string[] = [];
  const metrics = record(snapshot.metrics);
  if (metrics?.status === "unavailable") {
    gaps.push(metrics.reason === "metrics_not_configured"
      ? t("Prometheus metrics were not configured.")
      : t("Prometheus metrics were unavailable for this snapshot."));
  }
  if (Array.isArray(snapshot.logs_unavailable)) {
    const missing = snapshot.logs_unavailable.map(text).filter(value => value !== null);
    if (missing.length) gaps.push(t("Logs unavailable: {list}.", { list: missing.join(", ") }));
  }
  return gaps;
}
