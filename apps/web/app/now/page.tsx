"use client";
import {useEffect,useRef,useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
import {explorerHref,incidentHref,visibleScope,type Scope} from "../../lib/scope-link";
type Cluster={id:string;display_name:string;environment:string;namespaces:string[]};
type Workload={uid:string;name:string;kind:string;state:string;ready:number|null;desired:number|null};
type Inventory={observed_at:string;partial:boolean;coverage:Record<string,string>;items:Workload[]};
type Incident={id:string;pod:string;severity:string;signals:string[];last_seen:string;observation?:{state:string;checked_at?:string|null}};
type History={items:Incident[];total:number};
type Snapshot={fetched_at:string;inventory:Inventory|null;history:History|null;observed:number|null;critical:number|null;errors:string[]};
async function read<T>(path:string):Promise<T>{const r=await apiFetch(path);if(r.status!==200)throw new Error(errorText(r.status,r.body));return r.body as T;}
function Now(){
 const [clusters,setClusters]=useState<Cluster[]>([]),[cluster,setCluster]=useState(""),[namespace,setNamespace]=useState("");
 const [data,setData]=useState<Snapshot|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);const generation=useRef(0);
 useEffect(()=>{
  let active=true;
  read<{items:Cluster[]}>("/api/clusters").then(({items})=>{
   if(!active)return;
   setClusters(items);
   const search=window.location.search;
   if(!search)return;
   const scope=visibleScope(search,items);
   if(!scope){setError("The cluster or namespace in this link is unavailable to your account.");return;}
   setCluster(scope.cluster);
   setNamespace(scope.namespace);
   void load(scope);
  }).catch(e=>{if(active)setError(String(e));});
  return()=>{active=false;generation.current++;};
 },[]);

 function clear(){
  generation.current++;
  window.history.replaceState(null,"","/now");
  setData(null);
  setError("");
  setBusy(false);
 }

 async function load({cluster,namespace}:Scope){
  const request=++generation.current;
  window.history.replaceState(null,"",`/now?${new URLSearchParams({cluster,namespace})}`);
  setBusy(true);setData(null);setError("");
  const scope=new URLSearchParams({cluster_id:cluster,namespace});
  const results=await Promise.allSettled([read<Inventory>(`/api/clusters/${encodeURIComponent(cluster)}/workloads?${new URLSearchParams({namespace})}`),read<History>(`/api/incidents?${scope}&limit=10`),read<History>(`/api/incidents?${scope}&observation=observed&limit=1`),read<History>(`/api/incidents?${scope}&observation=observed&severity=critical&limit=1`)]);
  if(request!==generation.current)return;
  const [inventory,history,observed,critical]=results;const names=['Workloads','Incident history','Observed incidents','Critical incidents'];
  setData({fetched_at:new Date().toISOString(),inventory:inventory.status==='fulfilled'?inventory.value as Inventory:null,history:history.status==='fulfilled'?history.value as History:null,observed:observed.status==='fulfilled'?(observed.value as History).total:null,critical:critical.status==='fulfilled'?(critical.value as History).total:null,errors:results.flatMap((r,i)=>r.status==='rejected'?[`${names[i]}: ${String(r.reason)}`]:[])});setBusy(false);
 }
 const current=clusters.find(c=>c.id===cluster);const inventory=data?.inventory;
 const attention=inventory?.items.filter(w=>w.state!=='ready'&&w.state!=='scaled_to_zero')??[];
 function exportSnapshot(){if(!data)return;const safe={version:1,cluster_id:cluster,namespace,fetched_at:data.fetched_at,coverage:inventory?.coverage??null,partial:inventory?.partial??true,workloads:inventory?.items.map(({uid,name,kind,state,ready,desired})=>({uid,name,kind,state,ready,desired}))??null,incident_total:data.history?.total??null,observed_incidents:data.observed,critical_observed:data.critical,incidents:data.history?.items.map(i=>({id:i.id,pod:i.pod,severity:i.severity,signals:i.signals,last_seen:i.last_seen,observation:i.observation?.state??'unknown',observation_checked_at:i.observation?.checked_at??null}))??null,errors:data.errors};const url=URL.createObjectURL(new Blob([JSON.stringify(safe,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download=`aiops-now-${cluster}-${namespace}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
 const cards=[['Workloads inspected',inventory?inventory.items.length:null],['Controllers needing attention',inventory?attention.length:null],['Observed incidents',data?.observed??null],['Observed critical incidents',data?.critical??null]];
 return <><header className="ops-heading"><div><div className="ops-eyebrow">RESPOND / NOW</div><h1>Operations overview</h1><p>Kubernetes workload and incident status within your scope.</p></div><button className="ops-button" disabled={!data||busy} onClick={exportSnapshot}>Export snapshot</button></header>
 <section className="ops-panel"><div className="ops-filters"><select aria-label="Cluster" value={cluster} onChange={e=>{clear();setCluster(e.target.value);setNamespace("");}}><option value="">Select a cluster</option>{clusters.map(c=><option key={c.id} value={c.id}>{c.display_name} · {c.environment}</option>)}</select><select aria-label="Namespace" value={namespace} onChange={e=>{clear();setNamespace(e.target.value);}}><option value="">Select a namespace</option>{current?.namespaces.map(ns=><option key={ns}>{ns}</option>)}</select><button className="ops-button" disabled={!cluster||!namespace||busy} onClick={()=>load({cluster,namespace})}>{busy?'Loading…':'Load overview'}</button></div>
 {error&&<p role="alert" className="ops-callout">{error}</p>}
 {!data&&!busy&&<p className="ops-copy">Select a scope and load data to view its status.</p>}
 {data&&<><p className="ops-subtle">Snapshot {new Date(data.fetched_at).toLocaleString('en-US',{timeZone:'Asia/Ho_Chi_Minh'})} · refresh manually.</p>{data.errors.map(e=><p className="ops-callout" role="alert" key={e}>{e}</p>)}{inventory?.partial&&<p className="ops-callout">Partial coverage: {Object.entries(inventory.coverage).filter(([,v])=>v!=='available').map(([k,v])=>`${k}: ${v}`).join(' · ')}. Counts include accessible workloads only.</p>}
 <div className="now-metrics">{cards.map(([label,value])=><article className="now-metric" key={String(label)}><div className="ops-eyebrow">{label}</div><strong>{value??'—'}</strong><small>{value===null?'No data':'Within the selected scope'}</small></article>)}</div><p className="ops-subtle">Controller status reports Kubernetes readiness. Check the latest timestamp in each incident before acting on an observation.</p></>}
 </section>
 {data&&<div className="now-columns"><section className="ops-panel"><h2>Workloads to investigate</h2>{!inventory?<p className="ops-copy">Could not load inventory.</p>:attention.length?attention.slice(0,8).map(w=><article className="now-row" key={w.uid}><div><strong>{w.name}</strong><p>{w.kind} · {w.state} · {w.ready??'—'}/{w.desired??'—'} ready</p></div><a href={explorerHref({cluster,namespace},w.uid)}>Investigate ↗</a></article>):<p className="ops-copy">No controllers need attention in the available inventory.</p>}<a href={explorerHref({cluster,namespace})}>Open Workload Explorer ↗</a></section><section className="ops-panel"><h2>Recent incidents</h2>{!data.history?<p className="ops-copy">Could not load incident history.</p>:data.history.items.length?data.history.items.map(i=><article className="now-row" key={i.id}><div><strong>{i.pod}</strong><p>{i.severity} · {i.signals.join(', ')} · {i.observation?.state??'unknown'}</p><small>Last check: {i.observation?.checked_at?new Date(i.observation.checked_at).toLocaleString('en-US',{timeZone:'Asia/Ho_Chi_Minh'}):'Unknown'}</small></div><a href={incidentHref({cluster,namespace},i.id)}>View evidence ↗</a></article>):<p className="ops-copy">No incidents recorded in this scope.</p>}<p className="ops-subtle">Showing up to 10 of {data.history?.total??'—'} recorded incidents.</p></section></div>}
 <section className="ops-panel"><h2>Investigate, approve, and verify</h2><div className="ops-filters"><a href={cluster&&namespace?incidentHref({cluster,namespace}):"/incidents"}>Evidence & RCA ↗</a><a href="/gitops">GitOps PR ↗</a><a href="/runbooks">Runbook Memory ↗</a><a href="/approvals">Approvals ↗</a><a href="/alerts">Alerts & on-call ↗</a></div><p className="ops-subtle">Open FinOps to analyze a local cost CSV.</p></section></>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="viewer">{()=> <Now/>}</Gate></main>;}
