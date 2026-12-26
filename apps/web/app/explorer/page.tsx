"use client";
import { t, when } from "../../lib/i18n";
import {useEffect,useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
import {explorerHref,visibleExplorerScope} from "../../lib/scope-link";

type Cluster={id:string;display_name:string;environment:string;namespaces:string[]};
type Container={name:string;image:string;resources:{requests:Record<string,string>;limits:Record<string,string>}};
type Workload={uid:string;name:string;namespace:string;kind:string;state:string;ready:number|null;desired:number|null;created_at:string|null;generation:number|null;observed_generation:number|null;containers:Container[];gitops:string[];helm_managed:boolean};
type Inventory={cluster_id:string;namespace:string;observed_at:string;coverage:Record<string,string>;partial:boolean;items:Workload[]};
type Detail={workload:Workload;coverage:Record<string,string>;partial:boolean;observed_at:string;graph:{nodes:{uid:string;name:string;kind:string;state:string;restarts?:number;reasons?:string[]}[];edges:{from:string;to:string;relationship:string}[];omitted_nodes:number};revisions:{uid:string;name:string;revision:number|null;created_at:string|null;desired:number|null;containers:Container[]}[];omitted_revisions:number;history_status:string;history_note:string};
const states:Record<string,string>={ready:"Controller ready",needs_attention:"Needs attention",progressing:"Updating",unknown:"Insufficient data",scaled_to_zero:"Scaled to zero"};
function time(value:string|null){return value?when(value):t("No timestamp");}
async function read<T>(path:string):Promise<T>{const r=await apiFetch(path);if(r.status!==200)throw new Error(errorText(r.status,r.body));return r.body as T;}
async function inventoryFor(clusterId:string, ns:string) {
 const path=`/api/clusters/${encodeURIComponent(clusterId)}/workloads`;
 return read<Inventory>(`${path}?${new URLSearchParams({namespace:ns})}`);
}

async function detailFor(clusterId:string, ns:string, workload:Workload) {
 const path=`/api/clusters/${encodeURIComponent(clusterId)}/investigate`;
 const params=new URLSearchParams({namespace:ns,kind:workload.kind,name:workload.name});
 const result=await read<Detail>(`${path}?${params}`);
 if(result.workload.uid!==workload.uid) {
  throw new Error(t("This workload was replaced. Reload the namespace to see its current resources."));
 }
 return result;
}

function Explorer(){
 const [clusters,setClusters]=useState<Cluster[]>([]),[cluster,setCluster]=useState(""),[namespace,setNamespace]=useState("");
 const [data,setData]=useState<Inventory|null>(null),[detail,setDetail]=useState<Detail|null>(null),[selected,setSelected]=useState("");
 const [query,setQuery]=useState(""),[filter,setFilter]=useState("all"),[tab,setTab]=useState("Overview");
 const [busy,setBusy]=useState(true),[error,setError]=useState("");
 const current=clusters.find(c=>c.id===cluster);

 useEffect(()=>{
  let active=true;
  async function openExplorer() {
   try {
    const registry=await read<{items:Cluster[]}>("/api/clusters");
    if(!active)return;
    setClusters(registry.items);
    const search=window.location.search;
    if(!search){const [only]=registry.items;if(registry.items.length===1){setCluster(only.id);setNamespace(only.namespaces[0]??"");}return;}
    const scope=visibleExplorerScope(search,registry.items);
    if(!scope)throw new Error(t("The cluster or namespace in this link is unavailable to your account."));
    setCluster(scope.cluster);
    setNamespace(scope.namespace);
    const inventory=await inventoryFor(scope.cluster,scope.namespace);
    if(!active)return;
    setData(inventory);
    if(scope.uid) {
     const workload=inventory.items.find(item=>item.uid===scope.uid);
     if(!workload)throw new Error(t("The linked workload is unavailable in this inventory."));
     setSelected(workload.uid);
     const investigation=await detailFor(scope.cluster,scope.namespace,workload);
     if(active)setDetail(investigation);
    }
   } catch(e) {
    if(active)setError(e instanceof Error?e.message:t("Could not open Workload Explorer"));
   } finally {
    if(active)setBusy(false);
   }
  }
  void openExplorer();
  return()=>{active=false;};
 },[]);

 function clear(){setData(null);setDetail(null);setSelected("");setError("");setTab("Overview");}
 function clearScope(){window.history.replaceState(null,"","/explorer");clear();}
 async function load() {
  setBusy(true);
  clear();
  window.history.replaceState(null,"",explorerHref({cluster,namespace}));
  try {
   setData(await inventoryFor(cluster,namespace));
  } catch(e) {
   setError(e instanceof Error?e.message:t("Could not load workload inventory"));
  } finally {
   setBusy(false);
  }
 }

 async function inspect(workload:Workload) {
  setBusy(true);
  setError("");
  setDetail(null);
  setSelected(workload.uid);
  setTab("Overview");
  window.history.replaceState(null,"",explorerHref({cluster,namespace},workload.uid));
  try {
   setDetail(await detailFor(cluster,namespace,workload));
  } catch(e) {
   setError(e instanceof Error?e.message:t("Could not load resource relationships"));
  } finally {
   setBusy(false);
  }
 }
 const items=(data?.items??[]).filter(w=>(filter==="all"||w.kind===filter)&&`${w.name} ${w.kind} ${w.containers.map(c=>c.image).join(" ")}`.toLowerCase().includes(query.toLowerCase()));
 const all=data?.items??[];
 return <>
 <header className="ops-heading"><div><h1>{t("Workloads")}</h1><p>{t("Inspect workloads, ownership, and revisions.")}</p></div><span className="ops-preview">{t("Read-only")}</span></header>
 <div className="ops-filters"><select aria-label={t("Explorer cluster")} value={cluster} disabled={busy} onChange={e=>{setCluster(e.target.value);setNamespace(clusters.find(c=>c.id===e.target.value)?.namespaces[0]??"");clearScope();}}><option value="">{t("Select a cluster")}</option>{clusters.map(c=><option key={c.id} value={c.id}>{c.display_name} · {c.environment}</option>)}</select><select aria-label={t("Explorer namespace")} value={namespace} disabled={busy||!current} onChange={e=>{setNamespace(e.target.value);clearScope();}}>{current?.namespaces.map(ns=><option key={ns}>{ns}</option>)}</select><button className="ops-button" onClick={load} disabled={busy||!cluster||!namespace}>{t("Explore namespace")}</button><a className="ops-link" href="/clusters">{t("Incidents & logs ↗")}</a></div>
 {busy&&<p role="status" className="ops-subtle">{t("Reading the Kubernetes API…")}</p>}{error&&<div role="alert" className="ops-callout">{error}</div>}
 {!data&&!busy&&!error&&<section className="ops-panel"><h2>{t("Select a namespace")}</h2><p className="ops-copy">{t("Choose a cluster and namespace to view workloads and their resources.")}</p>{!clusters.length&&<p className="ops-subtle">{t("No clusters are available to this account. An administrator can configure the registry.")}</p>}</section>}
 {data&&<>
 <div className="ops-stats">{[["Observed workloads",String(all.length),data.partial?"Partial access or coverage":"In the selected namespace"],["Controller ready",String(all.filter(w=>w.state==="ready").length),"Controller readiness"],["Needs attention",String(all.filter(w=>w.state==="needs_attention"||w.state==="progressing").length),"Based on controller status"],["GitOps markers",String(all.filter(w=>w.gitops.length>0).length),"GitOps markers"]].map(([label,value,note])=><section key={label}><span>{t(label)}</span><strong>{value}</strong><small>{t(note)}</small></section>)}</div>
 <div className="explorer-coverage"><span>{t("Observed at")}{" "}{time(data.observed_at)}</span>{Object.entries(data.coverage).map(([kind,state])=><span className={state==="available"?"coverage-ok":"coverage-missing"} key={kind}>{kind} · {state==="available"?t("available"):t("unavailable")}</span>)}</div>
 <div className="ops-filters"><input aria-label={t("Search workloads")} placeholder={t("Search workloads or images…")} value={query} onChange={e=>setQuery(e.target.value)}/><select aria-label={t("Workload kind")} value={filter} onChange={e=>setFilter(e.target.value)}>{["all","Deployment","StatefulSet","DaemonSet"].map(k=><option key={k} value={k}>{k==="all"?t("All workload types"):k}</option>)}</select><span className="ops-subtle">{t("{n} results",{n:items.length})}</span></div>
 <div className="explorer-layout"><section className="ops-panel explorer-list"><div className="ops-panel-title">{t("Workload inventory")}{" "}<span>{namespace}</span></div>{items.map(w=><button disabled={busy} key={w.uid} className={`ops-incident ${selected===w.uid?"selected":""}`} aria-pressed={selected===w.uid} onClick={()=>inspect(w)}><div><span className="ops-eyebrow">{w.kind}</span><span className={w.state==="ready"?"coverage-ok":"coverage-missing"}>{w.ready??"—"}/{w.desired??"—"}</span></div><h3>{w.name}</h3><p>{t(states[w.state]??w.state)}</p><footer><span>{w.gitops.join(" · ")||t("No GitOps markers")}</span><span>{t("Details ↗")}</span></footer></button>)}{!items.length&&<p className="ops-copy">{t("No workloads match the current filters.")}</p>}</section>
 <section className="ops-panel explorer-detail">{!detail?<><div className="ops-eyebrow">{t("INVESTIGATION")}</div><h2>{t("Select a workload")}</h2><p className="ops-copy">{t("View resource requests and limits, ownership, and revisions retained by the cluster.")}</p><div className="ops-callout">{t("Relationships use owner UIDs. ReplicaSet revisions record controller history.")}</div></>:<>
 <div className="ops-eyebrow">{detail.workload.kind} / {namespace}</div><h2>{detail.workload.name}</h2><div className="ops-chips"><span>{t(states[detail.workload.state]??detail.workload.state)}</span><span>{detail.workload.ready??"—"}/{detail.workload.desired??"—"}{" "}{t("ready")}</span>{detail.workload.gitops.map(g=><span key={g}>{g}{" "}{t("marker")}</span>)}{detail.workload.helm_managed&&<span>{t("Helm marker")}</span>}</div>
 {detail.partial&&<div className="ops-callout">{t("Relationship data is incomplete.")}{" "}{Object.entries(detail.coverage).filter(([,v])=>v!=="available"&&v!=="not_applicable").map(([k,v])=>`${k}: ${v}`).join(" · ")}</div>}
 <div className="ops-tabs ops-detail-tabs" role="group" aria-label={t("Investigation views")}>{["Overview","Relationships","Revisions"].map(name=><button aria-pressed={tab===name} className={tab===name?"active":""} key={name} onClick={()=>setTab(name)}>{t(name)}</button>)}</div>
 {tab==="Overview"&&<><dl className="explorer-facts"><div><dt>{t("Generation / observed")}</dt><dd>{detail.workload.generation??"—"} / {detail.workload.observed_generation??"—"}</dd></div><div><dt>{t("Created")}</dt><dd>{time(detail.workload.created_at)}</dd></div><div><dt>{t("Observation")}</dt><dd>{time(detail.observed_at)}</dd></div></dl>{detail.workload.containers.map(c=><article key={c.name} className="explorer-container"><h3>{c.name}</h3><code>{c.image}</code><div className="explorer-resources"><span>{t("Requests")}<br/><b>{t("CPU")}{" "}{c.resources.requests.cpu??"—"}{" "}{t("· RAM")}{" "}{c.resources.requests.memory??"—"}</b></span><span>{t("Limits")}<br/><b>{t("CPU")}{" "}{c.resources.limits.cpu??"—"}{" "}{t("· RAM")}{" "}{c.resources.limits.memory??"—"}</b></span></div></article>)}<p className="ops-subtle">{t("Requests and limits show configured resources. GitOps markers indicate ownership.")}</p></>}
 {tab==="Relationships"&&<><p className="ops-copy">{t("Kubernetes controller ownership.")}</p><div className="explorer-graph">{[detail.workload.kind,"ReplicaSet","Pod"].filter((v,i,a)=>a.indexOf(v)===i).map(kind=><section key={kind}><h3>{kind}</h3>{detail.graph.nodes.filter(n=>n.kind===kind).map(n=><article key={n.uid}><strong>{n.name}</strong><small>{n.state}{n.restarts!==undefined?` · ${t("{n} restarts",{n:n.restarts})}`:""}</small>{n.reasons?.map(r=><small key={r}>{r}</small>)}{detail.graph.edges.filter(e=>e.to===n.uid).map(e=><small key={e.from}>↳ {detail.graph.nodes.find(parent=>parent.uid===e.from)?.name}</small>)}</article>)}</section>)}</div>{detail.graph.omitted_nodes>0&&<p className="ops-subtle">{t("Showing 200 nodes. Another")}{" "}{detail.graph.omitted_nodes}{" "}{t("nodes are hidden.")}</p>}<p className="ops-subtle">{t("Network traffic and service dependencies require separate telemetry.")}</p></>}
 {tab==="Revisions"&&<><div className="ops-callout">{t("Timestamps show when Kubernetes created each retained ReplicaSet.")}</div>{detail.history_status==="not_supported"?<p className="ops-copy">{t("Revision history is available for Deployments.")}</p>:detail.revisions.length===0?<p className="ops-copy">{t("No revisions are available in the current scope.")}</p>:<ol className="explorer-timeline">{detail.revisions.map(r=><li key={r.uid}><div className="ops-eyebrow">{t("REVISION")}{" "}{r.revision??t("UNKNOWN")}</div><h3>{r.name}</h3><p className="ops-subtle">{time(r.created_at)}{" "}{t("· desired")}{" "}{r.desired??"—"}</p>{r.containers.map(c=><code key={c.name}>{c.name} → {c.image}</code>)}</li>)}</ol>}{detail.omitted_revisions>0&&<p className="ops-subtle">{t("Another")}{" "}{detail.omitted_revisions}{" "}{t("revisions exceed the display limit of 50.")}</p>}</>}
 </>}</section></div></>}
 </>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="viewer">{()=> <Explorer/>}</Gate></main>;}
