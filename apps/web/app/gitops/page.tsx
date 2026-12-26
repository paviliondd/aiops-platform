"use client";
import { t } from "../../lib/i18n";
import {useEffect,useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
type Target={id:string;cluster_id:string;kind:string;namespace:string;name:string};
function GitOps(){
 const [targets,setTargets]=useState<Target[]>([]),[chosen,setChosen]=useState(""),[incident,setIncident]=useState(""),[replicas,setReplicas]=useState(2),[busy,setBusy]=useState(false),[error,setError]=useState(""),[result,setResult]=useState("");
 useEffect(()=>{let active=true;const hash=window.location.hash.slice(1);if(/^[a-f0-9-]{36}$/.test(hash))setIncident(hash);apiFetch("/api/gitops/targets").then(r=>{if(!active)return;if(r.status!==200)throw new Error(errorText(r.status,r.body));setTargets((r.body as {items:Target[]}).items);}).catch(e=>{if(active)setError(String(e));});return()=>{active=false;};},[]);
 async function propose(){const target=targets.find(t=>t.id===chosen);if(!target)return;setBusy(true);setError("");setResult("");try{const response=await apiFetch(`/api/gitops/targets/${target.id}/proposals`,"POST",{incident_id:incident,action:{type:"scale",kind:target.kind,namespace:target.namespace,name:target.name,replicas}});if(response.status!==201)throw new Error(errorText(response.status,response.body));setResult((response.body as {id:string}).id);}catch(e){setError(String(e));}finally{setBusy(false);}}
 return <><header className="ops-heading"><div><div className="ops-eyebrow">{t("CHANGE CONTROL / GITOPS")}</div><h1>{t("Review in Git. Apply deliberately.")}</h1><p>{t("Propose a manifest change on a separate branch and link the pull request to an incident and approval.")}</p></div><span className="ops-preview">{t("Approval required")}</span></header>
 <section className="ops-panel"><h2>{t("Propose a GitOps PR")}</h2><p className="ops-copy">{t("Use the UI to preview scaling or the API to preview resource patches. Select an allowed Deployment manifest in JSON or single-document YAML.")}</p>
 {!targets.length&&<p className="ops-callout">{t("No GitOps targets are available. An administrator can configure the repository, base branch, manifest path, and credentials on the server.")}</p>}
 <div className="ops-filters"><select aria-label={t("GitOps target")} disabled={busy} value={chosen} onChange={e=>setChosen(e.target.value)}><option value="">{t("Select a target")}</option>{targets.map(t=><option key={t.id} value={t.id}>{t.cluster_id} / {t.namespace} / {t.name}</option>)}</select><input aria-label={t("Incident ID")} placeholder={t("Incident ID")} value={incident} maxLength={100} onChange={e=>setIncident(e.target.value)}/><input aria-label={t("GitOps replica count")} type="number" min={0} max={100} value={replicas} onChange={e=>setReplicas(Number(e.target.value))}/><button className="ops-button" disabled={busy||!chosen||!incident} onClick={propose}>{t("Preview and request PR")}</button></div>
 {error&&<p role="alert" className="ops-callout">{error}</p>}{result&&<p role="status">{t("Approval request created")}{" "}{result}. <a href="/approvals">{t("Review approval ↗")}</a></p>}
 <p className="ops-subtle">{t("After approval, the server commits the approved change to a separate branch and opens a PR. If the result is unknown, check the repository before retrying.")}</p></section></>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="operator">{()=> <GitOps/>}</Gate></main>;}
