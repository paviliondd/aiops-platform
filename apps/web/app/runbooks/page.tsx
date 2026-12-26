"use client";
import { t } from "../../lib/i18n";
import {useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
import {atLeast,Me} from "../../lib/useMe";
import {card,input,btnPrimary,muted,mono} from "../../lib/ui";
function View({me}:{me:Me}) {
  const [incident,setIncident]=useState("");const [source,setSource]=useState("");const [id,setId]=useState("");
  const [operation,setOperation]=useState("save");const [days,setDays]=useState(30);const [message,setMessage]=useState("");
  const [items,setItems]=useState<Record<string,unknown>[]>([]);const [busy,setBusy]=useState(false);
  async function search(){setBusy(true);try{const r=await apiFetch(`/api/runbooks/suggestions/${encodeURIComponent(incident)}`);if(r.status===200){setItems((r.body as {items:Record<string,unknown>[]}).items);setMessage("");}else{setItems([]);setMessage(errorText(r.status,r.body));}}catch{setMessage(t("Could not reach the API to confirm the operation."));}finally{setBusy(false);}}
  async function propose(){setBusy(true);try{const r=await apiFetch("/api/runbooks/proposals","POST",{source_execution:source,operation,runbook_id:id||null,ttl_days:days});setMessage(r.status===201?t("Request created. Another user must approve it before an admin can apply it."):errorText(r.status,r.body));}catch{setMessage(t("Could not reach the API to confirm the operation."));}finally{setBusy(false);}}
  async function reuse(key:string){setBusy(true);try{const r=await apiFetch(`/api/runbooks/${encodeURIComponent(key)}/reuse`,"POST",{incident_id:incident});setMessage(r.status===201?`${t("Created preview and approval")} ${(r.body as {id:string}).id}. Another user must approve it.`:errorText(r.status,r.body));}catch{setMessage(t("Could not reach the API"));}finally{setBusy(false);}}
  async function read(){const r=await apiFetch(`/api/runbooks/${encodeURIComponent(id)}`);if(r.status===200){const row=r.body as Record<string,unknown>;setSource(String(row.source_execution));setItems([row]);setMessage(t("Management record loaded. Search by incident to check whether it can be reused."));}else setMessage(errorText(r.status,r.body));}
  return <><section style={card}><h2>{t("Find a verified runbook")}</h2><p style={muted}>{t("Suggestions require matching context, normalized logs, workload ownership, and pgvector. Reuse requires a new preview and approval.")}</p>
    <label>{t("Incident ID")}<input style={input} value={incident} onChange={e=>setIncident(e.target.value)}/></label><button style={btnPrimary} disabled={busy||!incident} onClick={search}>{t("Find runbooks")}</button>
    {items.map(item=><article style={card} key={String(item.id)}><h3>{String(item.id)}</h3><p>{t("Successful")}{" "}{String(item.success_count)}{" "}{t("· Failed")}{" "}{String(item.failure_count)}{" "}{t("· Expires")}{" "}{String(item.expires_at)}</p><pre style={{...mono,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{JSON.stringify(item,null,2)}</pre>{item.requires_new_proposal_and_approval===true&&atLeast(me.role,"operator")&&<button style={btnPrimary} disabled={busy} onClick={()=>reuse(String(item.id))}>{t("Create preview and approval")}</button>}</article>)}
    {!items.length&&<p style={muted}>{t("No matching runbooks. Continue the RCA investigation.")}</p>}</section>
    {atLeast(me.role,"admin")&&<section style={card}><h2>{t("Manage runbooks")}</h2><p style={muted}>{t("Saving or replacing a runbook requires a successful hotfix and a healthy watchdog result. Renewals preserve the action. You can disable or delete a runbook after rollback.")}</p>
      <label>{t("Source execution / approval ID")}<input style={input} value={source} onChange={e=>setSource(e.target.value)}/></label>
      <label>{t("Action")}<select style={input} value={operation} onChange={e=>setOperation(e.target.value)}><option value="save">{t("Save new runbook")}</option><option value="replace">{t("Replace from a successful execution")}</option><option value="renew">{t("Renew")}</option><option value="disable">{t("Disable")}</option><option value="delete">{t("Remove action content")}</option></select></label>
      <label>{t("Runbook ID (defaults to source ID)")}<input style={input} value={id} onChange={e=>setId(e.target.value)}/></label>
      <button style={btnPrimary} disabled={!id||busy} onClick={read}>{t("Load by ID")}</button>
      <label>{t("Retention (1–90 days)")}<input style={input} type="number" min={1} max={90} value={days} onChange={e=>setDays(Number(e.target.value))}/></label>
      <button style={btnPrimary} disabled={busy||!source} onClick={propose}>{t("Request approval")}</button></section>}
      {message&&<p role="status" style={{...mono,overflowWrap:"anywhere"}}>{message}</p>}</>;
}
export default function Page(){return <main className="ops-workspace"><h1>{t("Runbook Memory")}</h1><Gate min="viewer">{me=><View me={me}/>}</Gate></main>;}
