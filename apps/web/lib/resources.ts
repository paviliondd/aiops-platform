import { t } from "./i18n";
import { bytes, cores } from "./usage";

export type Finding = { check: string; level: string; namespace: string; target: string; facts: Record<string, string | number> };
type Measure = { used: number | null; total: number | null; percent: number | null };
type Reserved = Measure & { requested: number | null; allocatable: number | null; waiting: number | null };
export type Node = {
  name: string; ready: boolean; since: string | null; pressures: string[]; cordoned: boolean; roles: string[]; zone: string | null; machine: string | null; created_at: string | null;
  version: string | null; os: string | null; kernel: string | null; architecture: string | null; runtime: string | null; source: string | null; days_left: number | null;
  cpu: Reserved; memory: Reserved & { swap: number | null }; disk: Measure & { inodes_percent: number | null; waiting: number | null }; image_disk: (Measure & { inodes_percent: number | null }) | null;
  network: Traffic; pids: Measure; pods: Measure; gpus: { name: string; total: number; used: number | null }[];
};
export type Traffic = { rx: number | null; tx: number | null };
export type Space = { name: string; pods: number; pending: number; failed: number; restarts: number; cpu: number | null; memory: number | null; cpu_requested: number; memory_requested: number; rx: number | null; tx: number | null; storage: number | null; volumes: number; volume_size: number };
export type Volume = Measure & { namespace: string; name: string; phase: string; class: string | null; size: number | null; inodes_percent: number | null; used_by: string[]; days_left: number | null; created_at: string | null };
export type Quota = Measure & { namespace: string; name: string; resource: string };
export type Job = { namespace: string; kind: string; name: string; schedule: string | null; suspended: boolean; active: number; last_run: string | null; last_success: string | null; failed: boolean; reason: string | null };
type Total = { used: number | null; total: number | null };
export type Resources = {
  cluster_id: string; at: string; stale: boolean; coverage: Record<string, string>; nodes: Node[]; namespaces: Space[]; volumes: Volume[]; quotas: Quota[]; jobs: Job[]; findings: Finding[];
  summary: { nodes: number; ready: number; pods: number | null; pods_total: number | null; cpu: Total & { requested: number | null; allocatable: number | null }; memory: Total & { requested: number | null; allocatable: number | null }; disk: Total; rx: number | null; tx: number | null; survives_node_loss: boolean | null };
};
export type History = { from: string; until: string; step_seconds: number; metrics: Record<string, [string, number, number, number | null][]> };

export function percentOf(used: number | null, total: number | null): number | null {
  return used !== null && total ? used / total * 100 : null;
}

/** Bytes per second. Small amounts keep a unit in which they are not zero. */
export function rate(n: number | null): string {
  if (n === null) return "—";
  if (n < 1024) return `${Math.round(n)} B/s`;
  return n < 1048576 ? `${Number((n / 1024).toFixed(n < 10240 ? 1 : 0))} KiB/s` : `${bytes(n)}/s`;
}

/** A quota counts cores, bytes or plain objects, and only its name tells which. */
export function amount(resource: string, n: number | null): string {
  if (n === null) return "—";
  if (/(^|\.)(memory|storage|ephemeral-storage)$/.test(resource)) return bytes(n);
  return /(^|\.)cpu$/.test(resource) ? cores(n) : String(n);
}

export function fullIn(days: number | string | null | undefined): string {
  return days === null || days === undefined ? "" : Number(days) < 1 ? t("At this pace it is full within a day.") : t("At this pace it is full in {n} days.", { n: days });
}

/** One plain sentence for each thing that needs attention; null for checks this list does not know. */
export function explain(i: { check: string; target: string; facts: Finding["facts"] }): string | null {
  const f = i.facts, n = Math.round(Number(f.used_percent)), later = fullIn(f.days_left), sentence = (text: string) => later ? `${text} ${later}` : text;
  switch (i.check) {
    case "node_down": return t("Kubernetes lost contact with this node. Its pods move to other nodes if there is room.");
    case "node_pressure": return t("The node reports {condition}. Kubernetes may stop pods on it.", { condition: f.condition });
    case "node_disk": return sentence(t("The disk is {n}% full. Kubernetes usually starts removing pods at 90%.", { n }));
    case "node_image_disk": return t("The disk for images is {n}% full. New versions may fail to start.", { n });
    case "node_inodes": return t("{n}% of the disk's file entries (inodes) are used. At 100%, nothing can create a file, even with free space.", { n });
    case "node_memory": return t("{n}% of the memory is in use. Kubernetes stops pods when it runs out.", { n });
    case "node_cpu": return t("{n}% of the CPU is in use. Everything on this node gets slower.", { n });
    case "node_pids": return t("{n}% of the processes this node allows are running.", { n });
    case "node_pods": return t("{n}% of the pods this node allows are running. New pods need another node.", { n });
    case "cluster_full": return t("Pods already reserve {n}% of it. New pods may find no room.", { n });
    case "node_loss": return t("If this node stops, the remaining nodes cannot hold its pods. Add a node or lower the requests.");
    case "volume": return sentence(t("The volume is {n}% full.", { n }));
    case "volume_unbound": return t("The volume is in state {phase}, so the pod that needs it cannot start.", { phase: f.phase });
    case "quota": return t("{n}% of the quota for {resource} is used. At 100%, new pods or objects are refused.", { n, resource: f.resource });
    case "job_failed": return f.reason ? t("The last run failed: {reason}.", { reason: f.reason }) : t("The last run failed.");
    default: return null;
  }
}
