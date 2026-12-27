/** [time, average CPU cores, highest CPU cores, highest memory bytes] */
export type Point = [string, number, number, number];
export type Pod = {
  pod: string; workload: string; live: boolean; measured_at: string; cpu: number; memory: number; cpu_peak: number; memory_peak: number;
  cpu_request: number | null; cpu_limit: number | null; memory_request: number | null; memory_limit: number | null; cpu_percent: number | null; memory_percent: number | null; points: Point[];
  rx: number | null; tx: number | null; storage: number | null; network: [string, number, number][];
};
export type Usage = { hours: number; from: string; until: string; measured: boolean; step_seconds: number; pods: Pod[]; total_pods: number; live_pods: number; totals: Point[] };

export const MIB = 1048576, GIB = 1073741824;
const round = (n: number, digits: number) => String(Number(n.toFixed(digits)));

export function cores(n: number): string {
  return n < 1 ? `${round(n * 1000, n < 0.01 ? 1 : 0)}m` : round(n, 2);
}
export function bytes(n: number): string {
  return n >= GIB ? `${round(n / GIB, 2)} GiB` : `${round(n / MIB, n < 10 * MIB ? 1 : 0)} MiB`;
}

/** A round axis maximum at or above `peak`, so that half of it is a round number too. */
export function axisTop(peak: number, unit: number): number {
  if (!(peak > 0)) return unit;
  const scaled = peak / unit, power = 10 ** Math.floor(Math.log10(scaled));
  return [1, 2, 4, 5, 6, 8, 10].map(step => step * power).find(value => value >= scaled * (1 - 1e-9))! * unit;
}

/** Runs of neighbouring points. A longer pause means nothing was measured, so the line must stop there. */
export function runs(times: number[], step: number): number[][] {
  const gaps = times.slice(1).map((t, i) => t - times[i]).sort((a, b) => a - b);
  const usual = Math.max(step, gaps[Math.floor(gaps.length / 2)] ?? step), result: number[][] = [];
  times.forEach((time, i) => {
    if (i && time - times[i - 1] <= usual * 1.9) result[result.length - 1].push(i); else result.push([i]);
  });
  return result;
}

export function nearest(times: number[], wanted: number): number {
  return times.reduce((best, time, i) => Math.abs(time - wanted) < Math.abs(times[best] - wanted) ? i : best, 0);
}
