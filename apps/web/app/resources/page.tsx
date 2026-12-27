"use client";
import { Fragment, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { t } from "../../lib/i18n";
import { amount, explain, fullIn, percentOf, rate, type History, type Job, type Node, type Quota, type Resources, type Space, type Volume } from "../../lib/resources";
import { bytes, cores, GIB, MIB } from "../../lib/usage";
import { LineChart } from "../Chart";
import Gate from "../Gate";
import { Ago, Empty, ErrorNote, Severity, useClusters, useLoad } from "../shared";

const TABS = ["nodes", "namespaces", "volumes", "quotas", "jobs"] as const;
type Tab = typeof TABS[number];
const TAB_TEXT: Record<Tab, string> = { nodes: "Nodes", namespaces: "Namespaces", volumes: "Volumes", quotas: "Quotas", jobs: "Jobs" };
const PERIODS = [6, 24, 48];

/** A share of something limited. Above the mark it carries a symbol, so colour is never the only sign. */
function Meter({ percent, high = 80, bare, children }: { percent: number | null; high?: number; bare?: boolean; children?: ReactNode }) {
  if (percent === null) return <small>{children ?? t("not measured")}</small>;
  const near = percent >= high;
  return <div className="ui-share"><div className="ui-budget" aria-hidden="true"><b className={near ? "over" : ""} style={{ width: `${Math.min(100, Math.max(percent, 1))}%` }} /></div>
    <small>{near ? <span className="ops-critical"><span aria-hidden="true">▲ </span>{bare ? t("nearly full") : `${Math.round(percent)}%`}</span> : !bare && `${Math.round(percent)}%`}{children && <>{(near || !bare) && " · "}{children}</>}</small></div>;
}

function Tile({ label, used, total, format, note, high }: { label: string; used: number | null; total: number | null; format: (n: number) => string; note?: string; high?: number }) {
  const percent = percentOf(used, total);
  return <div className="now-metric"><span>{label}</span><strong>{percent === null ? "—" : `${Math.round(percent)}%`}</strong>
    <Meter percent={percent} high={high} bare>{used !== null && total ? t("{used} of {total}", { used: format(used), total: format(total) }) : undefined}</Meter>{note && <small className="ui-block">{note}</small>}</div>;
}

function Summary({ data }: { data: Resources }) {
  const s = data.summary, reserved = (part: { requested: number | null; allocatable: number | null }) => { const p = percentOf(part.requested, part.allocatable); return p === null ? undefined : t("Reserved by pods: {n}%", { n: Math.round(p) }); };
  if (!data.nodes.length) return null;
  return <><div className="now-metrics">
    <Tile label="CPU" {...s.cpu} format={cores} high={90} note={reserved(s.cpu)} />
    <Tile label={t("Memory")} {...s.memory} format={bytes} high={90} note={reserved(s.memory)} />
    <Tile label={t("Node disks")} {...s.disk} format={bytes} />
    <Tile label={t("Pods")} used={s.pods} total={s.pods_total} format={String} high={90} />
    <div className="now-metric"><span>{t("Network")}</span><strong className="ui-rate">{rate(s.rx)}</strong><small>{t("in")}</small><strong className="ui-rate">{rate(s.tx)}</strong><small>{t("out")}</small></div>
  </div>
  <p className="ops-subtle">{t("{ready} of {n} nodes are ready.", { ready: s.ready, n: s.nodes })}{s.survives_node_loss === true && ` ${t("If the largest node stops, the others can hold its pods.")}`}{s.nodes === 1 && ` ${t("With a single node, everything stops when it stops.")}`} {t("Measured:")} <Ago at={data.at} /></p></>;
}

function Charts({ query, kind }: { query: string; kind: "node" | "volume" }) {
  const [hours, setHours] = useState(24), { data, error } = useLoad<History>(`/api/resources/history?${query}&kind=${kind}&hours=${hours}`, 60);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const axis = { from: Date.parse(data.from), until: Date.parse(data.until), step: data.step_seconds * 1000 };
  const draw = (metric: string, title: string, format: (n: number) => string, unit: (peak: number) => number, limited = true, peak = false) => {
    const rows = data.metrics[metric]; if (!rows?.length) return null;
    const values = rows.map(r => r[peak ? 2 : 1]);
    return <LineChart key={metric} {...axis} title={title} times={rows.map(r => Date.parse(r[0]))} values={values} format={format} unit={unit(Math.max(...values))} limit={limited ? rows[rows.length - 1][3] ?? undefined : undefined} limitText={t("Capacity")} />;
  };
  const size = (peak: number) => peak >= GIB ? GIB : MIB, flow = (peak: number) => peak >= MIB ? MIB : peak >= 1024 ? 1024 : 1;
  const charts = [draw("cpu", "CPU", cores, () => 0.001), draw("memory", t("Memory"), bytes, size, true, true), draw("disk", t("Disk"), bytes, size, true, true), draw("rx", t("Network in"), rate, flow, false), draw("tx", t("Network out"), rate, flow, false), draw("pids", t("Processes"), n => String(Math.round(n)), () => 1)].filter(Boolean);
  return <><div className="ui-chips" role="group" aria-label={t("Period")}>{PERIODS.map(n => <button key={n} aria-pressed={hours === n} onClick={() => setHours(n)}>{t("{n} hr", { n })}</button>)}</div>
    {charts.length ? <div className="ui-charts">{charts}</div> : <p className="ops-subtle">{t("No measurements in this period yet.")}</p>}</>;
}

function Row({ id, open, onOpen, title, sub, cells, children }: { id: string; open?: boolean; onOpen?: () => void; title: ReactNode; sub?: ReactNode; cells: [string, ReactNode][]; children?: ReactNode }) {
  return <Fragment><tr className={open ? "open" : ""}>
    <th scope="row">{onOpen ? <button className="ui-link" aria-expanded={!!open} aria-controls={id} onClick={onOpen}>{title}</button> : <b>{title}</b>}{sub && <small className="ui-block">{sub}</small>}</th>
    {cells.map(([label, cell]) => <td key={label} data-label={label}>{cell}</td>)}</tr>
    {open && <tr id={id}><td colSpan={cells.length + 1}>{children}</td></tr>}</Fragment>;
}
function Table({ first, columns, children }: { first: string; columns: string[]; children: ReactNode }) {
  return <div className="ui-table ui-pods ui-wide"><table><thead><tr><th>{first}</th>{columns.map(c => <th key={c}>{c}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;
}

function NodeDetails({ node: n }: { node: Node }) {
  const waiting = [["CPU", n.cpu.waiting], [t("Memory"), n.memory.waiting], [t("Disk"), n.disk.waiting]] as [string, number | null][];
  const facts: [string, ReactNode][] = [[t("Kubernetes"), n.version], [t("System"), [n.os, n.kernel, n.architecture].filter(Boolean).join(" · ")], [t("Container runtime"), n.runtime], [t("Machine type"), n.machine], [t("Zone"), n.zone],
    [t("Processes"), n.pids.used !== null && n.pids.total ? t("{used} of {total}", { used: n.pids.used, total: n.pids.total }) : null], [t("Inodes used"), n.disk.inodes_percent !== null ? `${n.disk.inodes_percent}%` : null],
    [t("Disk for images"), n.image_disk?.used != null && n.image_disk.total ? t("{used} of {total}", { used: bytes(n.image_disk.used), total: bytes(n.image_disk.total) }) : null], [t("Swap used"), n.memory.swap ? bytes(n.memory.swap) : null],
    [t("Time lost waiting (last minute)"), waiting.some(w => w[1] !== null) ? waiting.filter(w => w[1] !== null).map(([name, v]) => `${name} ${v}%`).join(" · ") : null]];
  return <dl className="ui-details">{facts.filter(f => f[1]).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}

function Nodes({ rows, cluster, open, onOpen }: { rows: Node[]; cluster: string; open: string; onOpen: (id: string) => void }) {
  const worst = (n: Node) => n.ready ? Math.max(n.disk.percent ?? 0, n.memory.percent ?? 0, n.cpu.percent ?? 0) : 1000;
  return <Table first={t("Node")} columns={["CPU", t("Memory"), t("Disk"), t("Network"), t("Pods")]}>{[...rows].sort((a, b) => worst(b) - worst(a) || a.name.localeCompare(b.name)).map(n => <Row key={n.name} id={`node-${n.name}`} open={open === n.name} onOpen={() => onOpen(n.name)} title={n.name}
    sub={<>{n.ready ? t("Ready") : <span className="ops-critical"><span aria-hidden="true">▲ </span>{t("Not answering")}</span>}{n.cordoned && ` · ${t("takes no new pods")}`}{n.pressures.length > 0 && <span className="ops-critical"> · {n.pressures.join(", ")}</span>}{n.roles.length > 0 && ` · ${n.roles.join(", ")}`}</>}
    cells={[["CPU", <Meter key="c" percent={n.cpu.percent} high={90}>{n.cpu.total !== null && n.cpu.used !== null ? t("{used} of {total}", { used: cores(n.cpu.used), total: cores(n.cpu.total) }) : undefined}</Meter>],
      [t("Memory"), <Meter key="m" percent={n.memory.percent} high={90}>{n.memory.total !== null && n.memory.used !== null ? t("{used} of {total}", { used: bytes(n.memory.used), total: bytes(n.memory.total) }) : undefined}</Meter>],
      [t("Disk"), <Fragment key="d"><Meter percent={n.disk.percent}>{n.disk.total !== null && n.disk.used !== null ? t("{used} of {total}", { used: bytes(n.disk.used), total: bytes(n.disk.total) }) : undefined}</Meter>{n.days_left !== null && n.days_left <= 30 && <small className="ui-block">{fullIn(n.days_left)}</small>}</Fragment>],
      [t("Network"), <small key="n" className="ui-flow"><span>↓ {rate(n.network.rx)}</span><span>↑ {rate(n.network.tx)}</span></small>],
      [t("Pods"), <Fragment key="p">{n.pods.used ?? "—"}{n.pods.total ? <small> / {n.pods.total}</small> : null}{n.gpus.map(g => <small className="ui-block" key={g.name}>{g.name}: {t("{used} of {total}", { used: g.used ?? "?", total: g.total })}</small>)}</Fragment>]]}>
    <NodeDetails node={n} /><Charts kind="node" query={new URLSearchParams({ cluster_id: cluster, name: n.name }).toString()} /></Row>)}</Table>;
}

function Namespaces({ rows, cluster, elsewhere }: { rows: Space[]; cluster: string; elsewhere: number }) {
  return <><Table first={t("Namespace")} columns={["CPU", t("Memory"), t("Network"), t("Pods"), t("Volumes")]}>{[...rows].sort((a, b) => (b.memory ?? b.memory_requested) - (a.memory ?? a.memory_requested) || a.name.localeCompare(b.name)).map(n => <Row key={n.name} id={n.name} title={<Link href={`/usage?${new URLSearchParams({ cluster, namespace: n.name })}`}>{n.name}</Link>}
    cells={[["CPU", <Fragment key="c">{n.cpu === null ? "—" : cores(n.cpu)}<small className="ui-block">{t("reserved {n}", { n: cores(n.cpu_requested) })}</small></Fragment>],
      [t("Memory"), <Fragment key="m">{n.memory === null ? "—" : bytes(n.memory)}<small className="ui-block">{t("reserved {n}", { n: bytes(n.memory_requested) })}</small></Fragment>],
      [t("Network"), <small key="n" className="ui-flow"><span>↓ {rate(n.rx)}</span><span>↑ {rate(n.tx)}</span></small>],
      [t("Pods"), <Fragment key="p">{n.pods}<small className="ui-block">{[n.pending && t("{n} waiting", { n: n.pending }), n.failed && t("{n} failed", { n: n.failed }), n.restarts && t("{n} restarts", { n: n.restarts })].filter(Boolean).join(" · ")}</small></Fragment>],
      [t("Volumes"), <Fragment key="v">{n.volumes}{n.volume_size > 0 && <small className="ui-block">{bytes(n.volume_size)}</small>}{n.storage !== null && <small className="ui-block">{t("temporary {n}", { n: bytes(n.storage) })}</small>}</Fragment>]]} />)}</Table>
    {elsewhere > 0 && <p className="ops-subtle">{t("{n} more pods run in namespaces not shown here, such as kube-system or AIOps itself.", { n: elsewhere })}</p>}</>;
}

function Volumes({ rows, cluster, open, onOpen }: { rows: Volume[]; cluster: string; open: string; onOpen: (id: string) => void }) {
  return <><Table first={t("Volume")} columns={[t("Used"), t("Size"), t("Used by"), t("State")]}>{[...rows].sort((a, b) => (b.percent ?? -1) - (a.percent ?? -1) || a.name.localeCompare(b.name)).map(v => { const id = `${v.namespace}/${v.name}`; return <Row key={id} id={`volume-${id}`} open={open === id} onOpen={() => onOpen(id)} title={v.name} sub={v.namespace}
    cells={[[t("Used"), <Fragment key="u"><Meter percent={v.percent}>{v.used !== null && v.total ? t("{used} of {total}", { used: bytes(v.used), total: bytes(v.total) }) : undefined}</Meter>{v.days_left !== null && v.days_left <= 30 && <small className="ui-block">{fullIn(v.days_left)}</small>}</Fragment>],
      [t("Size"), <Fragment key="s">{v.size === null ? "—" : bytes(v.size)}{v.class && <small className="ui-block">{v.class}</small>}</Fragment>], [t("Used by"), v.used_by.join(", ") || <small key="b">{t("no pod")}</small>], [t("State"), v.phase]]}>
    <Charts kind="volume" query={new URLSearchParams({ cluster_id: cluster, name: v.name, namespace: v.namespace }).toString()} /></Row>; })}</Table>
    {rows.some(v => v.percent === null) && <p className="ops-subtle">{t("Volumes that are plain folders on a node (local-path, hostPath) cannot be measured one by one; watch the disk of the node instead. A volume that no pod uses is not measured either.")}</p>}</>;
}

function Quotas({ rows }: { rows: Quota[] }) {
  return <Table first={t("Quota")} columns={[t("Resource"), t("Used")]}>{[...rows].sort((a, b) => (b.percent ?? -1) - (a.percent ?? -1)).map(q => <Row key={`${q.namespace}/${q.name}/${q.resource}`} id={q.name} title={q.name} sub={q.namespace}
    cells={[[t("Resource"), q.resource], [t("Used"), <Meter key="u" percent={q.percent} high={90}>{t("{used} of {total}", { used: amount(q.resource, q.used), total: amount(q.resource, q.total) })}</Meter>]]} />)}</Table>;
}

function Jobs({ rows }: { rows: Job[] }) {
  return <Table first={t("Job")} columns={[t("Schedule"), t("Last run"), t("Last success"), t("State")]}>{[...rows].sort((a, b) => Number(b.failed) - Number(a.failed) || a.name.localeCompare(b.name)).map(j => <Row key={`${j.namespace}/${j.kind}/${j.name}`} id={j.name} title={j.name} sub={`${j.kind} · ${j.namespace}`}
    cells={[[t("Schedule"), j.schedule ? <code key="s">{j.schedule}</code> : "—"], [t("Last run"), j.last_run ? <Ago key="r" at={j.last_run} /> : "—"], [t("Last success"), j.last_success ? <Ago key="o" at={j.last_success} /> : "—"],
      [t("State"), j.failed ? <Fragment key="f"><span className="ops-critical"><span aria-hidden="true">▲ </span>{t("Failed")}</span>{j.reason && <small className="ui-block">{j.reason}</small>}</Fragment> : j.suspended ? t("Paused") : j.active ? t("Running") : t("OK")]]} />)}</Table>;
}

const REASONS: Record<string, string> = {
  kubernetes_request_denied: "AIOps may not read nodes in this cluster. Run ./install.sh install again with a cluster administrator account.",
  node_stats_denied: "The nodes refuse to give their figures. Run ./install.sh install again with a cluster administrator account.",
  node_stats_not_configured: "This installation does not read nodes yet. Upgrade it with ./install.sh install.",
  node_unreachable: "AIOps cannot reach port 10250 of these nodes, so their disk and network figures are missing. A firewall on the node usually blocks it: allow TCP port 10250 from the pod network and from the other nodes.",
};

function Page_() {
  const { clusters, error: clusterError } = useClusters();
  const [cluster, setCluster] = useState(""), [tab, setTab] = useState<Tab>("nodes"), [open, setOpen] = useState(""), [find, setFind] = useState("");
  useEffect(() => {
    if (!clusters.length) return;
    const asked = new URLSearchParams(window.location.search), wanted = asked.get("tab") as Tab;
    setCluster((clusters.find(c => c.id === asked.get("cluster")) ?? clusters[0]).id);
    if (TABS.includes(wanted)) setTab(wanted);
    setOpen(asked.get("open") ?? "");
  }, [clusters]);
  useEffect(() => { if (cluster) window.history.replaceState(null, "", `/resources?${new URLSearchParams({ cluster, tab, ...(open ? { open } : {}) })}`); }, [cluster, tab, open]);
  const { data, error } = useLoad<Resources>(cluster ? `/api/resources?cluster_id=${encodeURIComponent(cluster)}` : "", 60);
  const wanted = find.trim().toLowerCase(), match = <T extends { name: string; namespace?: string }>(rows: T[]) => rows.filter(r => `${r.name} ${r.namespace ?? ""}`.toLowerCase().includes(wanted));
  const toggle = (id: string) => setOpen(open === id ? "" : id), problem = data && REASONS[data.coverage.nodes !== "available" ? data.coverage.nodes : data.coverage.stats_reason ?? data.coverage.stats];
  const silent = data ? data.nodes.filter(n => n.source !== "kubelet").map(n => n.name) : [];
  return <>
    <header className="ops-heading"><div><h1>{t("Resources")}</h1><p>{t("What the whole cluster has, how much is used and what runs out first. Measured every minute.")}</p></div></header>
    {clusters.length > 1 && <div className="ui-filters"><label>{t("Cluster")}<select value={cluster} onChange={e => { setOpen(""); setCluster(e.target.value); }}>{clusters.map(c => <option key={c.id} value={c.id}>{c.display_name} · {c.environment}</option>)}</select></label></div>}
    <ErrorNote text={error || clusterError} />
    {!data ? !error && !clusterError && <p role="status">{t("Loading…")}</p> : <>
      {data.stale && <p className="ops-callout" role="status">{t("These figures are old. The collector may have stopped.")} <Ago at={data.at} /></p>}
      {problem && <p className="ops-callout" role="status">{t(problem)}{silent.length > 0 && <> {t("Nodes")}: {silent.slice(0, 10).join(", ")}{silent.length > 10 && ` +${silent.length - 10}`}</>}</p>}
      <Summary data={data} />
      {data.findings.length > 0 && <section className="ops-panel"><h2>{t("Needs attention")}</h2><ul className="ui-findings">{data.findings.slice(0, 20).map(i => <li key={`${i.check}/${i.namespace}/${i.target}/${i.facts.resource ?? i.facts.condition ?? ""}`}><Severity value={i.level} /><div><b>{i.check === "cluster_full" ? t(i.target === "cpu" ? "CPU" : "Memory") : i.target}</b> <small>{t(`check:${i.check}`)}{i.namespace && ` · ${i.namespace}`}</small><p>{explain(i)}</p></div></li>)}</ul></section>}
      <section className="ops-panel">
        <div className="ui-chips" role="group" aria-label={t("Show")}>{TABS.map(name => <button key={name} aria-pressed={tab === name} onClick={() => { setOpen(""); setTab(name); }}>{t(TAB_TEXT[name])} <small>{data[name].length}</small></button>)}</div>
        {data[tab].length > 8 && <div className="ui-filters"><label className="ui-grow">{t("Search")}<input type="search" maxLength={200} autoComplete="off" value={find} onChange={e => setFind(e.target.value)} /></label></div>}
        {!data[tab].length ? <Empty title={t("There is nothing of this kind in the cluster.")} /> : !match(data[tab] as { name: string }[]).length ? <Empty title={t("Nothing matches these filters.")} />
          : tab === "nodes" ? <Nodes rows={match(data.nodes)} cluster={cluster} open={open} onOpen={toggle} /> : tab === "namespaces" ? <Namespaces rows={match(data.namespaces)} cluster={cluster} elsewhere={(data.summary.pods ?? 0) - data.namespaces.reduce((sum, n) => sum + n.pods - n.pending, 0)} />
          : tab === "volumes" ? <Volumes rows={match(data.volumes)} cluster={cluster} open={open} onOpen={toggle} /> : tab === "quotas" ? <Quotas rows={match(data.quotas)} /> : <Jobs rows={match(data.jobs)} />}
      </section></>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Page_ />}</Gate></main>; }
