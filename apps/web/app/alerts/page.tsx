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
 return <><header className="ops-heading"><div><div className="ops-eyebrow">MONITORING / DELIVERY</div><h1>Alerts & on-call</h1><p>Theo dõi cấu hình kênh và hàng đợi gửi cảnh báo. Không hiển thị token hoặc địa chỉ người nhận.</p></div><button className="ops-button" disabled={busy} onClick={load}>{busy?'Đang kiểm tra…':'Kiểm tra lại'}</button></header>
 {error&&<p role="alert" className="ops-callout">{error}</p>}
 {status&&queue&&<><section className="ops-panel"><h2>Kênh thông báo</h2><p className="ops-copy">Thông báo {status.notifications.enabled?'đã bật':'đang tắt'} · Outbox {queue.enabled?'đã bật':'đang tắt'}</p><div className="ops-filters">{status.notifications.channels.map(c=><div className="ops-callout" key={c.type}><strong>{c.type}</strong><p>{c.configured?'Đã có cấu hình runtime; xem audit để xác nhận delivery.':'Chưa đủ cấu hình runtime.'}</p></div>)}</div><p className="ops-subtle">Chỉ gửi metadata incident. Credentials và đích nhận được cấu hình bằng Secret phía server. Khi đổi đích nhận phải đổi revision để hủy các delivery còn chờ của cấu hình cũ.</p></section>
 <section className="ops-panel"><h2>Hàng đợi delivery</h2><div className="ops-filters">{['pending','sending','sent','failed','unknown','canceled'].map(state=><article className="ops-callout" key={state}><div className="ops-eyebrow">{state}</div><strong style={{fontSize:28}}>{queue.counts[state]??0}</strong></article>)}</div><p className="ops-copy">Tối đa {queue.max_attempts} lần thử khi nhà cung cấp xác nhận throttle. Mất phản hồi hoặc worker dừng giữa lần gửi → unknown, không tự gửi lại. Sent là nhà cung cấp đã chấp nhận, chưa phải người trực đã đọc/acknowledge.</p><a href="/audit">Đối chiếu Audit ↗</a></section>
 <section className="ops-panel"><h2>On-call</h2><p className="ops-callout">Acknowledge/escalation và gọi điện chưa bật. Không dùng kênh này làm hệ thống paging duy nhất. Hot-fix vẫn cần approval và SSO riêng.</p></section></>}
 </>;
}
export default function Page(){return <main className="ops-workspace"><Gate min="admin">{()=> <Alerts/>}</Gate></main>;}
