"use client";
import { useState } from "react";
import { locale, t, when } from "../lib/i18n";
import { axisTop, bytes, cores, GIB, MIB, nearest, runs, type Pod, type Point } from "../lib/usage";

type Line = { value: number; label: string };
const clock = (ms: number, long: boolean) => new Date(ms).toLocaleString(locale(), long ? { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" } : { hour: "2-digit", minute: "2-digit" });

/** One measure over time. The pointer or the arrow keys read exact values; a pause in measuring is a gap, not a zero. */
export function LineChart({ title, times, values, format, unit, from, until, step, limit, limitText, request, mark }: {
  title: string; times: number[]; values: number[]; format: (n: number) => string; unit: number; from: number; until: number; step: number; limit?: number | null; limitText?: string; request?: number | null; mark?: { at: number; label: string };
}) {
  const [cursor, setCursor] = useState<number | null>(null);
  if (!times.length) return null;
  const peak = Math.max(...values), last = times.length - 1, shown = cursor === null ? last : Math.min(cursor, last);
  // A limit far above the line would flatten it; the caption still names the limit.
  const lines: Line[] = [...(limit ? [{ value: limit, label: limitText ?? t("Limit") }] : []), ...(request && request !== limit ? [{ value: request, label: t("Request") }] : [])];
  const drawn = lines.filter(l => l.value <= peak * 4), top = axisTop(Math.max(peak * 1.05, ...drawn.map(l => l.value * 1.05)), unit);
  const x = (time: number) => (time - from) / (until - from || 1) * 100, y = (value: number) => 100 - value / top * 100, long = until - from > 86400000;
  const move = (by: number) => setCursor(Math.max(0, Math.min(last, shown + by)));
  const used = limit ? `, ${limitText ? `${Math.round(values[shown] / limit * 100)}%` : t("{n}% of the limit", { n: Math.round(values[shown] / limit * 100) })}` : "";
  return <figure className="ui-chart">
    <figcaption><b>{title}</b> <span><strong>{format(values[shown])}</strong> <small>{clock(times[shown], true)}{used}</small></span></figcaption>
    <div className="ui-chart-body">
      <div className="ui-chart-y" aria-hidden="true"><span>{format(top)}</span><span>{format(top / 2)}</span><span>0</span></div>
      <div className="ui-chart-plot" role="slider" tabIndex={0} aria-label={t("{title}, read values with the arrow keys", { title })} aria-valuemin={0} aria-valuemax={last} aria-valuenow={shown}
        aria-valuetext={`${clock(times[shown], true)}: ${format(values[shown])}${used}`}
        onMouseLeave={() => setCursor(null)} onBlur={() => setCursor(null)}
        onPointerMove={e => { const box = e.currentTarget.getBoundingClientRect(); setCursor(nearest(times, from + (e.clientX - box.left) / box.width * (until - from))); }}
        onKeyDown={e => { const by = ({ ArrowLeft: -1, ArrowRight: 1, PageUp: 12, PageDown: -12, Home: -last, End: last } as Record<string, number>)[e.key]; if (by !== undefined) { e.preventDefault(); move(by); } }}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          {[0, 50, 100].map(v => <line key={v} x1="0" x2="100" y1={v} y2={v} className="grid" />)}
          {runs(times, step).filter(run => run.length > 1).map(run => { const path = run.map(i => `${x(times[i])},${y(values[i])}`).join(" ");
            return <g key={run[0]}><polygon points={`${x(times[run[0]])},100 ${path} ${x(times[run[run.length - 1]])},100`} /><polyline points={path} /></g>; })}
          {drawn.map(l => <line key={l.label} x1="0" x2="100" y1={y(l.value)} y2={y(l.value)} className="limit" />)}
          {mark && mark.at >= from && mark.at <= until && <line x1={x(mark.at)} x2={x(mark.at)} y1="0" y2="100" className="mark" />}
          {cursor !== null && <line x1={x(times[shown])} x2={x(times[shown])} y1="0" y2="100" className="cursor" />}
        </svg>
        {/* HTML on top of the stretched drawing, so text and dots keep their shape. */}
        {runs(times, step).filter(run => run.length === 1).map(([i]) => <i key={i} className="ui-chart-dot" style={{ left: `${x(times[i])}%`, top: `${y(values[i])}%` }} />)}
        {cursor !== null && <i className="ui-chart-dot now" style={{ left: `${x(times[shown])}%`, top: `${y(values[shown])}%` }} />}
        {drawn.filter((l, i) => !i || Math.abs(y(l.value) - y(drawn[0].value)) > 14).map(l => <span key={l.label} className="ui-chart-label" style={{ top: `${y(l.value)}%` }}>{l.label} {format(l.value)}</span>)}
        {mark && mark.at >= from && mark.at <= until && <span className={`ui-chart-mark${x(mark.at) > 70 ? " left" : ""}`} style={{ left: `${x(mark.at)}%` }}>▲ {mark.label}</span>}
      </div>
      <div className="ui-chart-x" aria-hidden="true"><span>{clock(from, long)}</span><span>{clock((from + until) / 2, long)}</span><span>{clock(until, long)}</span></div>
    </div>
    <small>{t("Highest: {n}", { n: format(peak) })}{lines.map(l => `. ${l.label}: ${format(l.value)}`).join("")}{!limit && limit !== undefined ? `. ${t("No limit is set")}` : ""}</small>
  </figure>;
}

/** CPU and memory have different units, so they are two charts, never one chart with two axes. */
export function UsageCharts({ points, from, until, step, pod, mark }: { points: Point[]; from: string; until: string; step: number; pod?: Pod; mark?: { at: string; label: string } }) {
  const times = points.map(p => Date.parse(p[0])), shared = { times, from: Date.parse(from), until: Date.parse(until), step: step * 1000, mark: mark && { at: Date.parse(mark.at), label: mark.label } };
  return <>
    <div className="ui-charts">
      <LineChart {...shared} title={t("CPU")} values={points.map(p => p[1])} format={cores} unit={0.001} limit={pod?.cpu_limit} request={pod?.cpu_request} />
      <LineChart {...shared} title={t("Memory")} values={points.map(p => p[3])} format={bytes} unit={Math.max(...points.map(p => p[3])) >= GIB ? GIB : MIB} limit={pod?.memory_limit} request={pod?.memory_request} />
    </div>
    <details><summary>{t("Show the numbers")}</summary><div className="ui-table ui-numbers"><table><thead><tr><th>{t("Time")}</th><th>CPU</th><th>{t("CPU peak")}</th><th>{t("Memory")}</th></tr></thead>
      <tbody>{[...points].reverse().map(p => <tr key={p[0]}><td>{when(p[0])}</td><td>{cores(p[1])}</td><td>{cores(p[2])}</td><td>{bytes(p[3])}</td></tr>)}</tbody></table></div></details>
  </>;
}

/** Shape only. The number stands next to it, and opening the row shows the full chart. */
export function Spark({ times, values, from, until, step }: { times: number[]; values: number[]; from: number; until: number; step: number }) {
  const top = Math.max(...values) * 1.1 || 1;
  return <svg className="ui-spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">
    {runs(times, step).map(run => <polyline key={run[0]} points={(run.length > 1 ? run : [run[0], run[0]]).map((i, n) => `${(times[i] - from) / (until - from || 1) * 100 + (run.length > 1 ? 0 : n)},${24 - values[i] / top * 23}`).join(" ")} />)}</svg>;
}
