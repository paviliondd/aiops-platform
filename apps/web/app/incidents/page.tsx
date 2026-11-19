"use client";
import {useEffect,useState} from "react";
import Gate from "../Gate";
import IncidentChange from "./IncidentChange";
import RcaSummary from "./RcaSummary";
import {atLeast} from "../../lib/useMe";
import {apiFetch,errorText} from "../../lib/auth";
import {incidentHref,incidentTarget,type Scope} from "../../lib/scope-link";

type Cluster={id:string;display_name:string;namespaces:string[]};
type Observation={state:"observed"|"not_observed"|"unknown";checked_at:string|null;changed_at:string|null};
type Entry={id:string;at:string;kind:string;previous?:string;state?:string};
type Incident={id:string;cluster_id:string;namespace:string;pod:string;severity:string;signals:string[];first_seen:string;last_seen:string;occurrences:number;analysis_status:string;evidence_hash:string;evidence:unknown;plan:unknown;observation:Observation;timeline:Entry[];timeline_omitted:number};
type Page={items:Incident[];total:number;offset:number;limit:number;next_offset:number|null};
type Investigation={incident_id:string;evidence_hash:string;answer:string;cited_evidence:string[];insufficient_evidence:boolean;missing_telemetry:string[]};
const observationLabels:Record<string,string>={observed:"Issue observed",not_observed:"Issue no longer observed",unknown:"Insufficient data"};
const analysisLabels:Record<string,string>={not_started:"Not started",running:"Analyzing",complete:"Complete",failed:"Needs review"};
function time(iso:string|null){return iso?new Date(iso).toLocaleString("en-US",{timeZone:"Asia/Ho_Chi_Minh"}):"No checks yet";}
async function read<T>(path:string){const r=await apiFetch(path);if(r.status!==200)throw new Error(errorText(r.status,r.body));return r.body as T;}
async function readIncident(id:string, scope:Scope|null) {
 const incident=await read<Incident>(`/api/incidents/${encodeURIComponent(id)}`);
 if(incident.id!==id || (scope&&(incident.cluster_id!==scope.cluster||incident.namespace!==scope.namespace))) {
  throw new Error("The incident does not match this link.");
 }
 return incident;
}
function eventText(entry:Entry){if(entry.kind==="detected")return "Incident detected";if(entry.kind==="observation_changed")return `${observationLabels[entry.previous??"unknown"]??entry.previous} → ${observationLabels[entry.state??"unknown"]??entry.state}`;return {analysis_started:"RCA started",analysis_complete:"Validated RCA saved",analysis_failed:"Analysis failed. Review the evidence."}[entry.kind]??entry.kind;}
function stale(row:Incident){return !row.observation.checked_at||Date.now()-Date.parse(row.observation.checked_at)>300000;}
function History({canPropose}:{canPropose:boolean}){
 const [clusters,setClusters]=useState<Cluster[]>([]),[page,setPage]=useState<Page|null>(null),[selected,setSelected]=useState<Incident|null>(null);
 const [cluster,setCluster]=useState(""),[namespace,setNamespace]=useState(""),[q,setQ]=useState(""),[severity,setSeverity]=useState(""),[observation,setObservation]=useState(""),[analysis,setAnalysis]=useState("");
 const [busy,setBusy]=useState(true),[error,setError]=useState(""),[tab,setTab]=useState("Timeline"),[activeParams,setActiveParams]=useState("");
 const [question,setQuestion]=useState(""),[asking,setAsking]=useState(false),[qaResult,setQaResult]=useState<Investigation|null>(null),[qaError,setQaError]=useState("");
 useEffect(()=>{
  let alive=true;
  async function openHistory() {
   try {
    const registry=await read<{items:Cluster[]}>("/api/clusters");
    if(!alive)return;
    setClusters(registry.items);
    const {scope,id}=incidentTarget(window.location.search,window.location.hash,registry.items);
    if(scope){setCluster(scope.cluster);setNamespace(scope.namespace);}
    if(id)setQ(id);
    const filters=new URLSearchParams({limit:"20"});
    if(scope){filters.set("cluster_id",scope.cluster);filters.set("namespace",scope.namespace);}
    if(id)filters.set("q",id);
    const result=await read<Page>(`/api/incidents?${filters}`);
    if(!alive)return;
    setPage(result);
    setActiveParams(filters.toString());
    if(id) {
     const incident=await readIncident(id,scope);
     if(alive){setSelected(incident);if(scope)setTab("Evidence");}
    }
   } catch(e) {
    if(alive)setError(e instanceof Error?e.message:"Could not load incident history");
   } finally {
    if(alive)setBusy(false);
   }
  }
  void openHistory();
  return()=>{alive=false;};
 },[]);
 const namespaces=[...new Set(clusters.filter(c=>!cluster||c.id===cluster).flatMap(c=>c.namespaces))].sort();
 function params(){const p=new URLSearchParams({limit:"20"});Object.entries({cluster_id:cluster,namespace,q,severity,observation,analysis_status:analysis}).forEach(([k,v])=>{if(v)p.set(k,v);});return p;}
 async function load(offset=0,useActive=false) {
  setBusy(true);
  setError("");
  setSelected(null);
  try {
   const filters=useActive?new URLSearchParams(activeParams):params();
   filters.set("offset",String(offset));
   const result=await read<Page>(`/api/incidents?${filters}`);
   setPage(result);
   setActiveParams(filters.toString());
   const scopeCluster=filters.get("cluster_id"),scopeNamespace=filters.get("namespace");
   const href=scopeCluster&&scopeNamespace
    ?incidentHref({cluster:scopeCluster,namespace:scopeNamespace})
    :"/incidents";
   window.history.replaceState(null,"",href);
  } catch(e) {
   setError(e instanceof Error?e.message:"Could not load incident history");
  } finally {
   setBusy(false);
  }
 }

 async function detail(row:Incident) {
  setBusy(true);
  setError("");
  setSelected(null);
  setQaResult(null);
  setQaError("");
  setTab("Timeline");
  try {
   const scope={cluster:row.cluster_id,namespace:row.namespace};
   setSelected(await readIncident(row.id,scope));
   window.history.replaceState(null,"",incidentHref(scope,row.id));
  } catch(e) {
   setError(e instanceof Error?e.message:"Could not load the incident");
  } finally {
   setBusy(false);
  }
 }
 async function askEvidence(){if(!selected||!question.trim())return;setAsking(true);setQaError("");setQaResult(null);try{const r=await apiFetch(`/api/incidents/${selected.id}/ask`,"POST",{question});if(r.status!==200)throw new Error(errorText(r.status,r.body));setQaResult(r.body as Investigation);}catch(e){setQaError(e instanceof Error?e.message:"Could not answer from incident evidence.");}finally{setAsking(false);}}
 async function exportPostmortem(){if(!selected)return;setBusy(true);setError("");try{const result=await read<{markdown:string}>(`/api/incidents/${selected.id}/postmortem`);const url=URL.createObjectURL(new Blob([result.markdown],{type:"text/markdown;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download=`incident-${selected.id}.md`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){setError(e instanceof Error?e.message:"Could not export the report");}finally{setBusy(false);}}
 return <><header className="ops-heading"><div><div className="ops-eyebrow">PERSONAL OPERATIONS / INCIDENT HISTORY</div><h1>Incidents</h1><p>Review incident evidence and changes in observed status.</p></div><a className="ops-link" href="/clusters">Collect evidence and view logs ↗</a></header>
 <div className="ops-notice">An observation records what the collector saw. A missing pod or missing permissions do not resolve an incident.</div>
 <form className="history-filters" onSubmit={e=>{e.preventDefault();load();}}><label>Cluster<select aria-label="Incident cluster" disabled={busy} value={cluster} onChange={e=>{setCluster(e.target.value);setNamespace("");}}><option value="">All accessible clusters</option>{clusters.map(c=><option key={c.id} value={c.id}>{c.display_name}</option>)}</select></label><label>Namespace<select aria-label="Incident namespace" disabled={busy} value={namespace} onChange={e=>setNamespace(e.target.value)}><option value="">All accessible namespaces</option>{namespaces.map(ns=><option key={ns}>{ns}</option>)}</select></label><label>Severity<select aria-label="Incident severity" disabled={busy} value={severity} onChange={e=>setSeverity(e.target.value)}><option value="">All</option><option value="critical">Critical</option><option value="warning">Warning</option></select></label><label>Observation<select aria-label="Incident observation" disabled={busy} value={observation} onChange={e=>setObservation(e.target.value)}><option value="">All</option>{Object.entries(observationLabels).map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></label><label>RCA<select aria-label="Incident analysis" disabled={busy} value={analysis} onChange={e=>setAnalysis(e.target.value)}><option value="">All</option>{Object.entries(analysisLabels).map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></label><label className="history-search">Search<input aria-label="Search incident history" placeholder="Pod, failure type, or incident ID…" maxLength={200} value={q} disabled={busy} onChange={e=>setQ(e.target.value)}/></label><button className="ops-button" disabled={busy} type="submit">Search</button></form>
 {busy&&<p className="ops-subtle" role="status">Loading history…</p>}{error&&<div className="ops-callout" role="alert">{error}</div>}
 {page&&<><div className="ops-panel-title history-count"><span>{page.total} matching incidents in your scope</span><span>{page.total?`${page.offset+1}–${Math.min(page.offset+page.items.length,page.total)}`:"0"} / {page.total}</span></div><div className="explorer-layout"><section className="ops-panel explorer-list"><div className="ops-panel-title">Investigation queue <span>20 per page</span></div>{page.items.map(row=><button key={row.id} className={`ops-incident ${selected?.id===row.id?"selected":""}`} disabled={busy} aria-pressed={selected?.id===row.id} onClick={()=>detail(row)}><div><span className={row.severity==="critical"?"ops-critical":"ops-warning"}>{row.severity}</span><small>{row.id.slice(0,8)}</small></div><h3>{row.pod}</h3><p>{row.signals.join(" · ")}</p><p className="ops-subtle">{row.cluster_id} / {row.namespace}</p><div><span className={row.observation.state==="not_observed"?"coverage-ok":"coverage-missing"}>{observationLabels[row.observation.state]}</span><small>{stale(row)?"Needs review":"Recent observation"}</small></div><footer><span>{analysisLabels[row.analysis_status]??row.analysis_status}</span><span>{row.occurrences} {row.occurrences === 1 ? "observation" : "observations"}</span></footer></button>)}{!page.items.length&&<p className="ops-copy" style={{padding:20}}>No incidents match these filters in your scope.</p>}<div className="history-pagination"><button disabled={busy||page.offset===0} onClick={()=>load(Math.max(0,page.offset-page.limit),true)}>← Previous</button><button disabled={busy||page.next_offset===null||page.next_offset>10000} onClick={()=>load(page.next_offset??0,true)}>Next →</button></div></section>
 <section className="ops-panel explorer-detail">{selected?<><div className="ops-eyebrow">{selected.cluster_id} / {selected.namespace}</div><h2>{selected.pod}</h2><button className="ops-button" disabled={busy} onClick={exportPostmortem}>Export postmortem as Markdown</button> <a className="ops-link" href={`/gitops#${selected.id}`}>Propose a GitOps PR ↗</a><div className="ops-chips"><span>{observationLabels[selected.observation.state]}</span><span>{analysisLabels[selected.analysis_status]??selected.analysis_status}</span><span>{selected.occurrences} {selected.occurrences === 1 ? "observation" : "observations"}</span></div>{stale(selected)&&<div className="ops-callout">The latest observation is missing or older than five minutes. Run the collector to refresh it.</div>}<dl className="explorer-facts"><div><dt>First detected</dt><dd>{time(selected.first_seen)}</dd></div><div><dt>Last observed</dt><dd>{time(selected.last_seen)}</dd></div><div><dt>Last observation check</dt><dd>{time(selected.observation.checked_at)}</dd></div></dl><div className="ops-tabs ops-detail-tabs" role="group" aria-label="Incident history views">{["Timeline","Evidence","RCA"].map(t=><button key={t} className={tab===t?"active":""} aria-pressed={tab===t} onClick={()=>setTab(t)}>{t}</button>)}</div>
 {tab==="Timeline"&&<><ol className="explorer-timeline history-timeline">{[...selected.timeline].sort((a,b)=>Date.parse(a.at)-Date.parse(b.at)).map(entry=><li key={entry.id}><div className="ops-eyebrow">{time(entry.at)}</div><h3>{eventText(entry)}</h3></li>)}</ol>{selected.timeline_omitted>0&&<p className="ops-subtle">Omitted {selected.timeline_omitted} intermediate events. Showing the first and most recent events.</p>}<p className="ops-subtle">This timeline stores up to 100 events. Runtime audit records are stored separately. Manual acknowledgment and resolution are unavailable.</p></>}
 {tab==="Evidence"&&<><p className="ops-subtle">The first snapshot is preserved as the basis for analysis.</p><code className="ops-subtle" style={{overflowWrap:"anywhere"}}>SHA256 {selected.evidence_hash}</code><pre className="ops-code" style={{whiteSpace:"pre-wrap",maxHeight:500,overflow:"auto"}}>{JSON.stringify(selected.evidence,null,2)}</pre></>}
 {tab==="RCA"&&<><RcaSummary plan={selected.plan} evidence={selected.evidence} status={selected.analysis_status} onViewEvidence={()=>setTab("Evidence")} /><p className="ops-subtle">System changes require a preview, a policy check, and approval.</p>{canPropose && <section className="ops-panel" style={{marginTop:"1rem"}}><h3>Ask about this incident</h3><p className="ops-subtle">Answers cite collected incident evidence and cannot make changes.</p><form onSubmit={e=>{e.preventDefault();void askEvidence();}}><div className="ops-filters"><label style={{flex:1}}>Investigation question<input value={question} minLength={3} maxLength={500} required disabled={asking} placeholder="Which log or event explains why the container restarted?" onChange={e=>setQuestion(e.target.value)}/></label></div><button className="ops-button" disabled={asking||question.trim().length<3}>{asking?"Reviewing evidence…":"Ask AI"}</button></form>{qaError&&<div className="ops-callout" role="alert">{qaError}</div>}{qaResult&&<div className="ops-callout"><p><strong>Answer:</strong> {qaResult.answer}</p><p className="ops-subtle">Sources: {qaResult.cited_evidence.length?qaResult.cited_evidence.join(", "):"None"} · Sufficient evidence: {qaResult.insufficient_evidence?"No":"Yes"}</p>{qaResult.missing_telemetry.length>0&&<p className="ops-subtle">Missing telemetry: {qaResult.missing_telemetry.join("; ")}</p>}</div>}</section>}{canPropose && <IncidentChange key={selected.id} incident={selected} />}</>}
 </>:<><div className="ops-eyebrow">INCIDENT WORKSPACE</div><h2>Select an incident</h2><p className="ops-copy">Open an incident to review its timeline, original evidence, and RCA.</p></>}</section></div></>}
 </>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="viewer">{me=> <History canPropose={atLeast(me.role,"operator")}/>}</Gate></main>;}
