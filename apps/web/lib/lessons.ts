export const CATEGORIES = ["application", "configuration", "resources", "image", "scheduling", "network", "dependency", "storage", "rollout", "unknown"];
export type Lesson = {
  id: string; incident_id: string | null; at: string; confirmed_by: string | null; updated_at: string; cluster_id: string | null; namespace: string | null; workload: string | null;
  category: string; root_cause: string; fix: string; shared: boolean; enabled: boolean; came_back: number; signals: string[]; helped: number; not_helped: number;
};
export type Reason = { kind: string; rule?: string; words?: string[] };
export type Match = { lesson: Lesson; score: number; strong: boolean; why: Reason[]; same_incident: boolean; my_vote: boolean | null | undefined };
export type Similar = { lesson: Lesson | null; ai_skipped: boolean; items: Match[] };
export type Rate = { measured: number; right: number; rate: number | null };
export type Lessons = {
  items: Lesson[]; matched: number; total: number; settings: { use_in_ai: boolean; reuse_known: boolean };
  quality: { rules: Rate; ai: Rate; memory: Rate & { covered: number; replayed: number }; votes: Rate; came_back: number };
};
/** Below this many cases a percentage says more about chance than about quality. */
export const ENOUGH = 10;
