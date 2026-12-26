"use client";
import { t } from "../../lib/i18n";
import {useCallback,useEffect,useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
type Status={notifications:{enabled:boolean;delivery:string;channels:{type:string;configured:boolean}[]};on_call:{voice_enabled:boolean;escalation_enabled:boolean}};
type Queue={enabled:boolean;counts:Record<string,number>;max_attempts:number;ambiguous_delivery:string;acknowledgement_enabled:boolean};
function Alerts(){
 const [status,setStatus]=useState<Status|null>(null),[queue,setQueue]=useState<Queue|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 const load=useCallback(async()=>{setBusy(true);setError("");try{const [s,q]=await Promise.all([apiFetch('/api/integrations/status'),apiFetch('/api/notifications/outbox')]);if(s.status!==200)throw new Error(errorText(s.status,s.body));if(q.status!==200)throw new Error(errorText(q.status,q.body));setStatus(s.body as Status);setQueue(q.body as Queue);}catch(e){setError(String(e));setStatus(null);setQueue(null);}finally{setBusy(false);}},[]);
 useEffect(()=>{load();},[load]);
 return <><header className="ops-heading"><div><h1>{t("Alerts & on-call")}</h1><p>{t("Review channel configuration and the alert delivery queue.")}</p></div><button className="ops-button" disabled={busy} onClick={load}>{busy?t("Checking…"):t("Check again")}</button></header>
 {error&&<p role="alert" className="ops-callout">{error}</p>}
 {status&&queue&&<><section className="ops-panel"><h2>{t("Notification channels")}</h2><p className="ops-copy">{t("Notifications")}{" "}{status.notifications.enabled?t("on"):t("off")}{" "}{t("· Outbox")}{" "}{queue.enabled?t("on"):t("off")}</p>{!status.notifications.channels.length&&<p className="ops-callout">{t("No channel yet. Run ./install.sh notify to add Telegram, Slack or Teams.")}</p>}<div className="ops-filters">{status.notifications.channels.map(c=><div className="ops-callout" key={c.type}><strong>{c.type}</strong><p>{c.configured?t("Configured. Check the audit log for delivery results."):t("Configuration incomplete.")}</p></div>)}</div><p className="ops-subtle">{t("Alerts contain incident metadata. Configure credentials and recipients on the server. Update the configuration revision when changing recipients to cancel pending deliveries to the previous destination.")}</p></section>
 <section className="ops-panel"><h2>{t("Delivery queue")}</h2><div className="ops-filters">{['pending','sending','sent','failed','unknown','canceled'].map(state=><article className="ops-callout" key={state}><div className="ops-subtle">{t(`delivery:${state}`)}</div><strong style={{fontSize:28}}>{queue.counts[state]??0}</strong></article>)}</div><p className="ops-copy">{t("Up to")}{" "}{queue.max_attempts}{" "}{t("attempts after provider throttling. An unknown outcome requires review. Sent means the provider accepted the alert.")}</p><a href="/audit">{t("Open audit log ↗")}</a></section>
 <section className="ops-panel"><h2>{t("On-call")}</h2><p className="ops-callout">{t("Unacknowledged critical incidents are sent again as escalations. Rotations and phone calls are not included.")}</p></section></>}
 </>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="admin">{()=> <Alerts/>}</Gate></main>;}
