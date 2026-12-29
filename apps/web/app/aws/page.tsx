"use client";
import { useState } from "react";
import { t } from "../../lib/i18n";
import Gate from "../Gate";
import { Ago, ChangeRow, Empty, ErrorNote, Severity, useLoad, type Change } from "../shared";

type Facts = Record<string, string | number | boolean | null>;
type Finding = { id: string; rule: string; level: string; type: string; resource: string; name: string; region: string; facts: Facts; stale_since?: string };
type Resource = { type: string; id: string; region: string; name: string; state: string; facts: Facts };
type Account = { id: string; account_id: string; regions: string[]; at: string | null; read_at: string | null; error: string | null; coverage: Record<string, string>; resources: Resource[]; findings: Finding[]; truncated: boolean;
  nodes: Record<string, { cluster_id: string; node: string }> };
type Data = { items: Account[]; policy: object };

function Setup({ policy }: { policy: object }) {
  return <section className="ops-panel"><Empty title={t("AWS is not connected")}>{t("AIOps can watch the machines, load balancers, databases and alarms next to your clusters. It only reads.")}</Empty>
    <ol className="aws-steps"><li>{t("Create a role in the account with this policy and nothing else.")}<details><summary>{t("The policy AIOps needs")}</summary><pre className="ops-code">{JSON.stringify(policy, null, 2)}</pre></details></li>
      <li>{t("Let AIOps assume that role, as the guide docs/AWS.md describes.")}</li><li>{t("Install again with your list of accounts: ./install.sh install --aws accounts.json")}</li></ol></section>;
}

const words = (facts: Facts) => Object.fromEntries(Object.entries(facts).map(([k, v]) => [k, v === null ? "—" : String(v)]));

function View({ account: a }: { account: Account }) {
  const [kind, setKind] = useState("");
  const missing = [...new Set(Object.entries(a.coverage).filter(([, code]) => code !== "available").map(([key]) => { const [region, part] = key.split("/"); return a.regions.length > 1 ? `${t(`aws-part:${part}`)} (${region})` : t(`aws-part:${part}`); }))];
  const kinds = [...new Set(a.resources.map(r => r.type))], shown = a.resources.filter(r => !kind || r.type === kind);
  return <section className="ops-panel aws-account"><h2>{a.id}</h2><p className="ops-subtle">{a.account_id}, {a.regions.join(", ")}{a.read_at && <>, {t("Last read").toLowerCase()} <Ago at={a.read_at} /></>}</p>
    {!a.at && <Empty title={t("The first reading has not finished yet.")} />}
    {a.error ? <p className="ops-callout">{t(`why:${a.error}`)} {t("This account could not be read, so nothing here says it is healthy.")}</p>
      : missing.length > 0 && <p className="ops-callout">{t("Not read: {list}. These parts may have problems nobody sees.", { list: missing.join(", ") })}</p>}
    {a.findings.length > 0 ? <><h3>{t("Needs attention")}</h3><ul className="ui-findings">{a.findings.map(f => <li key={f.id}><Severity value={f.level} /><div><b>{f.name}</b> <small>{t(`aws-type:${f.type}`)}, {f.region}</small>
      <p>{t(`aws-rule:${f.rule}`, words(f.facts))}</p>{f.stale_since && <p><small>{t("The last reading could not confirm this. Last seen")} <Ago at={f.stale_since} /></small></p>}</div></li>)}</ul></>
      : a.at && !a.error && <p>{t("Nothing is wrong in what could be read.")}</p>}
    {a.resources.length > 0 && <><h3>{t("Resources")}</h3><div className="ui-filters"><label>{t("Kind")}<select value={kind} onChange={e => setKind(e.target.value)}><option value="">{t("All kinds")}</option>{kinds.map(k => <option key={k} value={k}>{t(`aws-type:${k}`)}</option>)}</select></label></div>
      <div className="ui-table"><table><thead><tr><th>{t("Name")}</th><th>{t("Kind")}</th><th>{t("State")}</th></tr></thead><tbody>{shown.slice(0, 200).map(r => <tr key={r.type + r.region + r.id}>
        <td><b>{r.name}</b><small className="aws-id">{r.name !== r.id && r.type !== "node_group" ? `${r.id}, ` : ""}{r.region}</small>{a.nodes[r.id] && <small className="aws-id">{t("Node {node}", { node: a.nodes[r.id].node })}</small>}</td>
        <td>{t(`aws-type:${r.type}`)}{(r.facts.size || r.facts.engine) && <small className="aws-id">{[r.facts.size, r.facts.engine].filter(Boolean).join(", ")}</small>}</td>
        <td>{r.state.replaceAll("_", " ")}{r.facts.public === true && <small className="aws-id">{t("public")}</small>}</td></tr>)}</tbody></table></div>
      {a.truncated && <p className="ops-subtle">{t("Only the first 2,000 resources are listed.")}</p>}</>}
  </section>;
}

function Aws() {
  const { data, error } = useLoad<Data>("/api/aws", 120), { data: changes } = useLoad<{ items: Change[] }>(data?.items.length ? "/api/aws/changes" : "", 120);
  if (!data) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  return <>
    <header className="ops-heading"><div><h1>AWS</h1><p>{t("Machines, load balancers, databases and alarms next to your clusters. Read only.")}</p></div></header>
    <ErrorNote text={error} />
    {data.items.length ? data.items.map(a => <View key={a.id} account={a} />) : <Setup policy={data.policy} />}
    {changes && <section className="ops-panel"><h2>{t("Changes in AWS")}</h2>{changes.items.length ? <ul className="ui-changes">{changes.items.map(c => <ChangeRow key={c.id} change={c} />)}</ul> : <p>{t("Nobody changed anything in the last 24 hours.")}</p>}</section>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Aws />}</Gate></main>; }
