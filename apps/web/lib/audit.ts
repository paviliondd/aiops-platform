import { t } from "./i18n";
import { describe, type Action } from "./story";

/** What an id in the log stands for, looked up by the API when the log is read. */
export type Named = { kind: "approval" | "incident" | "pattern" | "lesson"; id: string; name?: string; text?: string; cluster_id?: string; namespace?: string; route?: string | null; stack?: string | null; requested_by?: string; actions?: Action[] };

const KEY = "audit:";
const ID = /^(?:[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,64})$/;

/** "approval.approved" in words. Each alert source writes under its own name, so those share one sentence. */
export function actionText(action: string): string {
  const key = KEY + (/\.(webhook_(?:received|rejected))$/.exec(action)?.[1] ?? action), text = t(key);
  return text === key ? action : text;
}

/** What the entry is about. An id nobody could name is shortened; the details keep it in full. */
export function targetText(target: string, named?: Named, person?: string): string {
  if (named?.kind === "approval") return named.actions?.length ? named.actions.map(a => `${describe(a)}${a.namespace ? ` (${a.namespace})` : ""}`).join("; ") : `${t(`route:${named.route ?? "other"}`)}${named.stack ? `: ${named.stack}` : ""}`;
  if (named) return `${named.name ?? named.id}${named.namespace ? ` (${named.namespace})` : ""}`;
  if (person && person !== target) return `${person} (${target})`;
  return ID.test(target) ? `${target.slice(0, 8)}…` : target;
}

export function targetLink(named?: Named): string | null {
  if (named?.kind === "incident") return `/incidents?incident=${encodeURIComponent(named.id)}`;
  if (named?.kind === "pattern") return `/logs?pattern=${encodeURIComponent(named.id)}`;
  return named?.kind === "lesson" ? "/memory" : null;
}
