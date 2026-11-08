"use client";
import {useState} from "react";
import Gate from "../Gate";
import {apiFetch,errorText} from "../../lib/auth";
import {atLeast,Me} from "../../lib/useMe";
import {card,input,btnPrimary,muted,mono} from "../../lib/ui";
function View({me}:{me:Me}) {
  const [incident,setIncident]=useState("");const [source,setSource]=useState("");const [id,setId]=useState("");
  const [operation,setOperation]=useState("save");const [days,setDays]=useState(30);const [message,setMessage]=useState("");
  const [items,setItems]=useState<Record<string,unknown>[]>([]);const [busy,setBusy]=useState(false);
  async function search(){setBusy(true);try{const r=await apiFetch(`/api/runbooks/suggestions/${encodeURIComponent(incident)}`);if(r.status===200){setItems((r.body as {items:Record<string,unknown>[]}).items);setMessage("");}else{setItems([]);setMessage(errorText(r.status,r.body));}}finally{setBusy(false);}}
  async function propose(){setBusy(true);try{const r=await apiFetch("/api/runbooks/proposals","POST",{source_execution:source,operation,runbook_id:id||null,ttl_days:days});setMessage(r.status===201?"Đã tạo yêu cầu. Người khác cần duyệt tại Approvals; Admin mới thực thi thao tác lưu/quản lý.":errorText(r.status,r.body));}finally{setBusy(false);}}
  return <><section style={card}><h2>Tìm phương án đã được xác nhận</h2><p style={muted}>Chỉ gợi ý khi trùng ngữ cảnh và mẫu log chuẩn hóa. Mỗi lần sử dụng cần preview và approval mới. Thiếu chủ sở hữu workload hoặc pgvector chưa bật sẽ không trả gợi ý.</p>
    <label>Incident ID<input style={input} value={incident} onChange={e=>setIncident(e.target.value)}/></label><button style={btnPrimary} disabled={busy||!incident} onClick={search}>Tìm runbook</button>
    {items.map(item=><article style={card} key={String(item.id)}><h3>{String(item.id)}</h3><p>Thành công {String(item.success_count)} · Thất bại {String(item.failure_count)} · Hết hạn {String(item.expires_at)}</p><pre style={{...mono,whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{JSON.stringify(item,null,2)}</pre><a href="/clusters">Tạo preview và yêu cầu mới</a></article>)}
    {!items.length&&<p style={muted}>Chưa có gợi ý. Tiếp tục điều tra RCA khi chưa có phương án phù hợp.</p>}</section>
    {atLeast(me.role,"admin")&&<section style={card}><h2>Quản lý có phê duyệt</h2><p style={muted}>Nguồn phải là hot-fix đã chạy, có incident và watchdog healthy. Tắt/xóa vẫn được phép nếu nguồn về sau bị rollback. Gia hạn giữ nguyên hành động; muốn đổi hành động cần một ca khắc phục mới đã kiểm chứng.</p>
      <label>Source execution / approval ID<input style={input} value={source} onChange={e=>setSource(e.target.value)}/></label>
      <label>Thao tác<select style={input} value={operation} onChange={e=>setOperation(e.target.value)}><option value="save">Lưu mới</option><option value="renew">Gia hạn</option><option value="disable">Tắt</option><option value="delete">Xóa nội dung hành động</option></select></label>
      <label>Runbook ID (mặc định source ID)<input style={input} value={id} onChange={e=>setId(e.target.value)}/></label>
      <label>Hạn dùng (1–90 ngày)<input style={input} type="number" min={1} max={90} value={days} onChange={e=>setDays(Number(e.target.value))}/></label>
      <button style={btnPrimary} disabled={busy||!source} onClick={propose}>Tạo yêu cầu phê duyệt</button></section>}
      {message&&<p role="status" style={{...mono,overflowWrap:"anywhere"}}>{message}</p>}</>;
}
export default function Page(){return <main style={{maxWidth:1000,margin:"32px auto",padding:"0 24px"}}><h1>Runbook Memory</h1><Gate min="viewer">{me=><View me={me}/>}</Gate></main>;}
