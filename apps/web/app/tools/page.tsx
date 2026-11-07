"use client";

import { useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { btnPrimary, card, h2, input, mono, muted, td, th } from "../../lib/ui";
import Gate from "../Gate";

const SAMPLE = `2026-10-30T10:00:01Z ERROR connecting to postgresql://appuser:Tr0ub4dor@db.internal:5432/app
Authorization: Bearer abcDEF123456ghiJKL789
DB_PASSWORD=S3cr3tP@ssw0rd!
aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
{"api_key": "abcd1234efgh5678", "region": "ap-southeast-1"}
pod web-5d8f7c9b6d-abcde restarted (OOMKilled), liên hệ ops@example.com`;

function Scrubber() {
  const [text, setText] = useState(SAMPLE);
  const [out, setOut] = useState<{ text: string; findings: Record<string, number> } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    const r = await apiFetch("/api/tools/scrub", "POST", { text });
    if (r.status === 200) {
      setOut(r.body as { text: string; findings: Record<string, number> });
      setErr(null);
    } else setErr(errorText(r.status, r.body));
  }

  return (
    <>
      <section style={card}>
        <h2 style={h2}>Đầu vào (log, manifest, tin nhắn chat...)</h2>
        <textarea style={{ ...input, ...mono, minHeight: 180 }} value={text} onChange={(e) => setText(e.target.value)} />
        <button style={{ ...btnPrimary, marginTop: 10 }} onClick={run}>Lọc bí mật</button>
        {err && <p style={{ color: "#ff8a8a" }}>{err}</p>}
      </section>
      {out && (
        <section style={card}>
          <h2 style={h2}>Kết quả</h2>
          <pre style={{ ...mono, whiteSpace: "pre-wrap", wordBreak: "break-word", margin: 0 }}>{out.text}</pre>
          <h2 style={{ ...h2, marginTop: 16 }}>Đã phát hiện</h2>
          {Object.keys(out.findings).length === 0 ? (
            <p style={muted}>Không phát hiện bí mật nào.</p>
          ) : (
            <table style={{ borderCollapse: "collapse", fontSize: 13 }}>
              <thead><tr><th style={th}>Loại</th><th style={th}>Số lần</th></tr></thead>
              <tbody>
                {Object.entries(out.findings).map(([k, v]) => (
                  <tr key={k}><td style={td}>{k}</td><td style={td}>{v}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </>
  );
}

export default function Page() {
  return (
    <main style={{ maxWidth: 900, margin: "32px auto", padding: "0 24px" }}>
      <h1 style={{ marginBottom: 4 }}>Bộ lọc bí mật</h1>
      <p style={{ ...muted, marginTop: 0 }}>
        Thử bộ lọc che password, token, API key, chuỗi kết nối, email... trước khi dữ liệu tới LLM hoặc Audit Log.
        Đây là lớp phòng thủ, không thay thế việc không đưa bí mật vào log.
      </p>
      <Gate min="viewer">{() => <Scrubber />}</Gate>
    </main>
  );
}
