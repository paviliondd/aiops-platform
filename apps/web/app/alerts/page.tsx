"use client";
import {useCallback,useEffect,useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
type Status={notifications:{enabled:boolean;delivery:string;channels:{type:string;configured:boolean}[]};on_call:{voice_enabled:boolean;escalation_enabled:boolean}};
type Queue={enabled:boolean;counts:Record<string,number>;max_attempts:number;ambiguous_delivery:string;acknowledgement_enabled:boolean};
function Alerts(){
 const [status,setStatus]=useState<Status|null>(null),[queue,setQueue]=useState<Queue|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 const load=useCallback(async()=>{setBusy(true);setError("");try{const [s,q]=await Promise.all([apiFetch('/api/integrations/status'),apiFetch('/api/notifications/outbox')]);if(s.status!==200)throw new Error(errorText(s.status,s.body));if(q.status!==200)throw new Error(errorText(q.status,q.body));setStatus(s.body as Status);setQueue(q.body as Queue);}catch(e){setError(String(e));setStatus(null);setQueue(null);}finally{setBusy(false);}},[]);
 useEffect(()=>{load();},[load]);
 return <><header className="ops-heading"><div><div className="ops-eyebrow">MONITORING / DELIVERY</div><h1>Alerts & on-call</h1><p>Review channel configuration and the alert delivery queue.</p></div><button className="ops-button" disabled={busy} onClick={load}>{busy?'Checking…':'Check again'}</button></header>
 {error&&<p role="alert" className="ops-callout">{error}</p>}
 {status&&queue&&<><section className="ops-panel"><h2>Notification channels</h2><p className="ops-copy">Notifications {status.notifications.enabled?'enabled':'disabled'} · Outbox {queue.enabled?'enabled':'disabled'}</p><div className="ops-filters">{status.notifications.channels.map(c=><div className="ops-callout" key={c.type}><strong>{c.type}</strong><p>{c.configured?'Configured. Check the audit log for delivery results.':'Configuration incomplete.'}</p></div>)}</div><p className="ops-subtle">Alerts contain incident metadata. Configure credentials and recipients on the server. Update the configuration revision when changing recipients to cancel pending deliveries to the previous destination.</p></section>
 <section className="ops-panel"><h2>Delivery queue</h2><div className="ops-filters">{['pending','sending','sent','failed','unknown','canceled'].map(state=><article className="ops-callout" key={state}><div className="ops-eyebrow">{state}</div><strong style={{fontSize:28}}>{queue.counts[state]??0}</strong></article>)}</div><p className="ops-copy">Up to {queue.max_attempts} attempts after provider throttling. An unknown outcome requires review. Sent means the provider accepted the alert.</p><a href="/audit">Open audit log ↗</a></section>
 <section className="ops-panel"><h2>On-call</h2><p className="ops-callout">Acknowledgment, escalation, and phone alerts are unavailable. Changes still require approval.</p></section></>}
 </>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="admin">{()=> <Alerts/>}</Gate></main>;}
