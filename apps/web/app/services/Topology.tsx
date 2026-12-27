"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { t } from "../../lib/i18n";
import { Empty, ErrorNote, State, useLoad } from "../shared";

type Node = { id: string; kind: string; name: string; column: number; state?: string; hosts?: string[]; ports?: number[]; replicas?: number | null; ready?: number | null; missing?: boolean };
type Map = { nodes: Node[]; edges: { from: string; to: string; broken: boolean }[]; coverage: Record<string, string> };
const COLUMNS = ["Entry points", "Services", "Workloads"];

/** Three columns. Lines are drawn behind real elements, so names stay readable, selectable and keyboard accessible. */
export default function Topology({ cluster, namespace, onOpen }: { cluster: string; namespace: string; onOpen: (kind: string, name: string) => void }) {
  const { data, error } = useLoad<Map>(`/api/topology?${new URLSearchParams({ cluster_id: cluster, namespace })}`, 60);
  const box = useRef<HTMLDivElement>(null), [lines, setLines] = useState<{ key: string; d: string; broken: boolean; from: string; to: string }[]>([]), [focus, setFocus] = useState(""), [width, setWidth] = useState(0);
  useEffect(() => {
    if (!box.current) return;
    const watcher = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    watcher.observe(box.current);
    return () => watcher.disconnect();
  }, [!!data]);
  useLayoutEffect(() => {
    if (!box.current || !data) return;
    const root = box.current.getBoundingClientRect(), at = (id: string) => box.current?.querySelector(`[data-node="${CSS.escape(id)}"]`)?.getBoundingClientRect();
    setLines(data.edges.flatMap(e => {
      const a = at(e.from), b = at(e.to);
      if (!a || !b || b.left <= a.right) return [];
      const [x1, y1, x2, y2] = [a.right - root.left, a.top + a.height / 2 - root.top, b.left - root.left, b.top + b.height / 2 - root.top], mid = (x1 + x2) / 2;
      return [{ key: `${e.from}>${e.to}`, d: `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`, broken: e.broken, from: e.from, to: e.to }];
    }));
  }, [data, width]);
  if (!data) return error ? <section className="ops-panel"><ErrorNote text={error} /></section> : <p role="status">{t("Loading…")}</p>;
  const blocked = ["services", "ingresses"].filter(k => data.coverage[k] !== "available");
  const near = new Set(focus ? [focus, ...data.edges.flatMap(e => e.from === focus ? [e.to] : e.to === focus ? [e.from] : [])] : []);
  return <section className="ops-panel">
    {blocked.length > 0 && <p className="ops-callout">{t("Could not read: {list}. Update the read permissions of the collector.", { list: blocked.join(", ") })}</p>}
    {!data.nodes.length ? <Empty title={t("This namespace has no workloads.")} /> : <div className="ui-map" ref={box}>
      <svg aria-hidden="true" className="ui-map-lines">{lines.map(l => <path key={l.key} d={l.d} className={l.broken ? "broken" : focus && (l.from === focus || l.to === focus) ? "focus" : ""} />)}</svg>
      {COLUMNS.map((title, column) => <div key={title} className="ui-map-column"><h3>{t(title)}</h3>
        {data.nodes.filter(n => n.column === column).map(n => <button key={n.id} data-node={n.id} className={focus && !near.has(n.id) ? "ui-node dim" : "ui-node"} onMouseEnter={() => setFocus(n.id)} onMouseLeave={() => setFocus("")} onFocus={() => setFocus(n.id)} onBlur={() => setFocus("")}
          onClick={() => { if (column === 2) onOpen(n.kind, n.name); }}>
          <strong>{n.name}</strong>{n.state && <State value={n.state} />}
          <small>{n.missing ? t("This Service does not exist") : n.hosts ? n.hosts.join(", ") || t("any host") : n.ports ? n.ports.map(p => `:${p}`).join(" ") : `${n.kind}${n.replicas === null || n.replicas === undefined ? "" : ` · ${n.ready ?? 0}/${n.replicas}`}`}</small></button>)}</div>)}
    </div>}
    <details><summary>{t("Connections as a table")}</summary><div className="ui-table"><table><thead><tr><th>{t("From")}</th><th>{t("To")}</th><th>{t("State")}</th></tr></thead><tbody>{data.edges.map(e => <tr key={e.from + e.to}><td>{e.from}</td><td>{e.to}</td><td>{e.broken ? t("broken") : t("connected")}</td></tr>)}</tbody></table></div></details>
  </section>;
}
