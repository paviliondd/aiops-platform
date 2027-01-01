import { t } from "./i18n";

export type Stage = "analyze" | "resolve" | "validate" | "done";
export type Look = { look: string; result: "suspect" | "clear" | "no_data"; fact: string; id?: string } & Record<string, unknown>;
export type Linked = { id: string; name: string; namespace: string; severity: string };
export type Related = { origin: (Linked & { how: string; via: string | null }) | null; affected: Linked[] };
export type Action = { type: string; kind: string; namespace: string; name: string; to_revision?: number; replicas?: number; patch?: { spec?: { template?: { spec?: { containers?: Container[] } } } } };
type Values = Record<string, Record<string, string> | undefined>;
type Container = { name: string; resources?: Values };
export type Sample = { at: string; state: "healthy" | "progressing" | "broken" | "unreadable"; reasons: string[] };
export type StoryChange = {
  approval_id: string; state: string; action: Action | null; requested_by: string; requested_at: string; approvals: number; required_approvals: number; started_at: string | null; watch: Sample[];
  recovery: { verdict: string; at: string; reasons: string[]; basis: "metrics" | "workload" } | null; rollback: { state: string; reason?: string; automatic?: boolean } | null; auto_rollback: boolean;
};
export type Draft = { root_cause: { vi: string; en: string }; category: string; source: "ai" | "rules"; fix: string | null; action: Action | null };
export type Story = { stage: Stage; looks: Look[]; related: Related; change: StoryChange | null; lesson_draft: Draft | null };
export type Board = { stages: Record<string, Stage>; related: Record<string, Related>; problems: number; counts: Record<string, number> };

export const STAGES = ["detect", "analyze", "resolve", "validate"] as const;
/** How many of the four stages are behind an incident. The stage at that index is the current one. */
export const reached = (stage: Stage): number => stage === "done" ? 4 : STAGES.indexOf(stage);

/** A change in words a reviewer can check. */
export function describe(action: Action): string {
  const name = action.name;
  if (action.type === "rollout_undo") return action.to_revision ? t("Roll {name} back to revision {n}", { name, n: action.to_revision }) : t("Roll {name} back to the previous revision", { name });
  if (action.type === "rollout_restart") return t("Restart {name}", { name });
  if (action.type === "scale") return t("Set {name} to {n} replicas", { name, n: action.replicas ?? 0 });
  return t("Change CPU or memory of {name}", { name });
}

export type Snapshot = { replicas?: number | null; resources?: Container[] };
/** What each value was and what it becomes, read from the approved request itself. */
export function difference(action: Action, before: Snapshot | undefined): { field: string; from: string; to: string }[] {
  if (action.type === "scale") return [{ field: t("Replicas"), from: String(before?.replicas ?? "—"), to: String(action.replicas) }];
  return (action.patch?.spec?.template?.spec?.containers ?? []).flatMap(c => Object.entries(c.resources ?? {}).flatMap(([kind, values]) => Object.entries(values ?? {}).map(([name, to]) => ({
    field: `${c.name}: ${t(`resource:${kind}-${name}`)}`, from: before?.resources?.find(b => b.name === c.name)?.resources?.[kind]?.[name] ?? t("not set"), to }))));
}

export function lookText(look: Look): string {
  const values = Object.fromEntries(Object.entries(look).filter(([, v]) => typeof v === "string" || typeof v === "number")) as Record<string, string | number>;
  if (look.fact === "line_explains") return String(look.line);
  if (Array.isArray(look.signals)) values.signals = look.signals.join(", ");
  if (typeof values.minutes === "number") values.when = values.minutes < 1 ? t("just before the incident") : t("{n} minutes before the incident", { n: values.minutes });
  return t(`look:${look.fact}`, values);
}
export const reasonsText = (reasons: string[]): string => reasons.map(r => t(`watch:${r}`)).join(", ");
