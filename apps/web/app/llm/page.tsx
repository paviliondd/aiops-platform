"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { atLeast, Me } from "../../lib/useMe";
import { badge, btnPrimary, card, fmtTime, h2, input, mono, muted, td, th } from "../../lib/ui";
import Gate from "../Gate";

type Status = {
  configured: boolean; config_error: string | null; cost_tracking: boolean;
  providers: { provider: string; model: string; has_key: boolean; input_usd_per_mtok: number; output_usd_per_mtok: number }[];
  daily_budget_usd: number; spent_today_usd: number; remaining_usd: number; max_input_chars: number; max_output_tokens: number;
};
type Usage = {
  at: string; actor: string; purpose: string; provider: string; model: string; status: string;
  input_tokens: number; output_tokens: number; cost_usd: number; error: string | null;
};
type Result = {
  text: string; provider: string; model: string; input_tokens: number; output_tokens: number;
  cost_usd: number; fallback_used: boolean; redactions: Record<string, number>;
};

function LlmView({ me }: { me: Me }) {
  const [st, setSt] = useState<Status | null>(null);
  const [usage, setUsage] = useState<Usage[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("Giải thích ngắn gọn CrashLoopBackOff trong Kubernetes là gì?");
  const [system, setSystem] = useState("");
  const [res, setRes] = useState<Result | null>(null);
  const [callErr, setCallErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await apiFetch("/api/llm/status");
    if (r.status === 200) setSt(r.body as Status);
    else setErr(errorText(r.status, r.body));
    if (atLeast(me.role, "approver")) {
      const u = await apiFetch("/api/llm/usage?limit=20");
      if (u.status === 200) setUsage((u.body as { items: Usage[] }).items);
    }
  }, [me.role]);

  useEffect(() => {
    load().catch(() => setErr("Không gọi được API"));
  }, [load]);

  async function run() {
    setBusy(true); setRes(null); setCallErr(null);
    const r = await apiFetch("/api/llm/complete", "POST", { prompt, system, purpose: "playground" });
    setBusy(false);
    if (r.status === 200) setRes(r.body as Result);
    else setCallErr(errorText(r.status, r.body));
    load().catch(() => {});
  }

  return (
    <>
      <section style={card}>
        <h2 style={h2}>Trạng thái gateway</h2>
        {err && <p style={{ color: "#ff8a8a" }}>{err}</p>}
        {st && (
          <>
            <p>
              <span style={badge(st.configured ? "green" : "yellow")}>{st.configured ? "ĐÃ CẤU HÌNH" : "CHƯA CẤU HÌNH"}</span>{" "}
              {st.config_error && <span style={{ color: "#ff8a8a" }}>{st.config_error}</span>}
            </p>
            {!st.configured && (
              <p style={muted}>
                Đặt biến <code>LLM_PROVIDERS</code> (JSON) và API key trong file <code>.env</code>, rồi chạy lại
                <code> docker compose up -d api</code>. Xem README mục “LLM Gateway”. Tên model nằm hoàn toàn trong cấu hình.
              </p>
            )}
            <p>
              Ngân sách ngày: <b>${st.daily_budget_usd}</b> · đã dùng <b>${st.spent_today_usd}</b> · còn <b>${st.remaining_usd}</b>
              {!st.cost_tracking && st.configured && (
                <span style={{ ...badge("yellow"), marginLeft: 8 }}>thiếu đơn giá: chi phí không được theo dõi chính xác</span>
              )}
            </p>
            <ol style={{ paddingLeft: 20 }}>
              {st.providers.map((p, i) => (
                <li key={i}>
                  {p.provider} · <span style={mono}>{p.model}</span>{" "}
                  <span style={badge(p.has_key ? "green" : "red")}>{p.has_key ? "có API key" : "thiếu API key"}</span>
                  {i > 0 && <span style={muted}> (dự phòng)</span>}
                </li>
              ))}
            </ol>
          </>
        )}
      </section>

      {atLeast(me.role, "operator") && (
        <section style={card}>
          <h2 style={h2}>Thử gọi LLM</h2>
          <p style={{ ...muted, marginTop: 0 }}>Prompt được che bí mật/PII trước khi gửi. Audit Log chỉ ghi metadata, không ghi nội dung.</p>
          <input style={{ ...input, marginBottom: 8 }} placeholder="System prompt (tùy chọn)" value={system} onChange={(e) => setSystem(e.target.value)} />
          <textarea style={{ ...input, minHeight: 110 }} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          <button style={{ ...btnPrimary, marginTop: 10 }} onClick={run} disabled={busy || !prompt.trim()}>
            {busy ? "Đang gọi..." : "Gửi"}
          </button>
          {callErr && <p style={{ color: "#ff8a8a" }}>{callErr}</p>}
          {res && (
            <div style={{ marginTop: 10 }}>
              <pre style={{ ...mono, whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{res.text}</pre>
              <p style={muted}>
                {res.provider}/{res.model} · {res.input_tokens} vào / {res.output_tokens} ra · ${res.cost_usd}
                {res.fallback_used && " · đã dùng nhà cung cấp dự phòng"}
                {Object.keys(res.redactions).length > 0 && ` · đã che: ${JSON.stringify(res.redactions)}`}
              </p>
            </div>
          )}
        </section>
      )}

      {atLeast(me.role, "approver") && (
        <section style={card}>
          <h2 style={h2}>Nhật ký sử dụng gần đây</h2>
          {usage.length === 0 ? <p style={muted}>Chưa có lần gọi nào.</p> : (
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr>{["Thời gian", "Người", "Nhà cung cấp/model", "Trạng thái", "Token vào/ra", "USD"].map((h) => <th key={h} style={th}>{h}</th>)}</tr></thead>
                <tbody>
                  {usage.map((u, i) => (
                    <tr key={i}>
                      <td style={td}>{fmtTime(u.at)}</td><td style={td}>{u.actor}</td>
                      <td style={{ ...td, ...mono }}>{u.provider}/{u.model}</td>
                      <td style={td}><span style={badge(u.status === "ok" ? "green" : "red")}>{u.status}</span> {u.error}</td>
                      <td style={td}>{u.input_tokens}/{u.output_tokens}</td><td style={td}>{u.cost_usd}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </>
  );
}

export default function Page() {
  return (
    <main style={{ maxWidth: 900, margin: "32px auto", padding: "0 24px" }}>
      <h1 style={{ marginBottom: 4 }}>LLM Gateway</h1>
      <p style={{ ...muted, marginTop: 0 }}>Cổng gọi LLM duy nhất: đa nhà cung cấp, dự phòng, giới hạn ngân sách, che bí mật.</p>
      <Gate min="viewer">{(me) => <LlmView me={me} />}</Gate>
    </main>
  );
}
