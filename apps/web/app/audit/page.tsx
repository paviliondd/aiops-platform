"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { badge, btn, card, fmtTime, h2, mono, muted, td, th } from "../../lib/ui";
import Gate from "../Gate";

type Entry = {
  seq: number; ts: string; actor: string; action: string; target: string;
  details: unknown; prev_hash: string; hash: string;
};
type Verify = { ok: boolean; checked: number; head: string | null; bad_seq: number | null; reason: string | null };

function AuditView() {
  const [items, setItems] = useState<Entry[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [verify, setVerify] = useState<Verify | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (before?: number) => {
    const r = await apiFetch(`/api/audit?limit=25${before ? `&before=${before}` : ""}`);
    if (r.status !== 200) return setErr(errorText(r.status, r.body));
    const b = r.body as { items: Entry[]; next_before: number | null };
    setErr(null);
    setItems((prev) => (before ? [...prev, ...b.items] : b.items));
    setNext(b.next_before);
  }, []);

  useEffect(() => {
    load().catch(() => setErr("Không gọi được API"));
  }, [load]);

  async function runVerify() {
    setBusy(true);
    const r = await apiFetch("/api/audit/verify");
    setBusy(false);
    if (r.status === 200) setVerify(r.body as Verify);
    else setErr(errorText(r.status, r.body));
  }

  return (
    <>
      <section style={card}>
        <h2 style={h2}>Kiểm tra toàn vẹn chuỗi hash</h2>
        <p style={{ ...muted, marginTop: 0 }}>
          Mỗi bản ghi chứa hash của bản ghi trước. Sửa hoặc xóa một bản ghi bất kỳ sẽ làm vỡ chuỗi.
        </p>
        <button style={btn} onClick={runVerify} disabled={busy}>
          {busy ? "Đang kiểm tra..." : "Kiểm tra chuỗi hash"}
        </button>
        {verify && (
          <div style={{ marginTop: 8 }}>
            <span style={badge(verify.ok ? "green" : "red")}>{verify.ok ? "CHUỖI HỢP LỆ" : "CHUỖI BỊ PHÁ"}</span>{" "}
            <span style={muted}>đã kiểm tra {verify.checked} bản ghi</span>
            {!verify.ok && (
              <p style={{ color: "#ff8a8a" }}>
                Hỏng tại bản ghi #{verify.bad_seq}: {verify.reason}
              </p>
            )}
            {verify.head && <p style={{ ...mono, ...muted }}>head: {verify.head}</p>}
          </div>
        )}
      </section>

      <section style={card}>
        <h2 style={h2}>Nhật ký (mới nhất trước)</h2>
        {err && <p style={{ color: "#ff8a8a" }}>{err}</p>}
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                {["#", "Thời gian", "Người", "Hành động", "Đối tượng", "Chi tiết", "Hash"].map((h) => (
                  <th key={h} style={th}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((e) => {
                const d = JSON.stringify(e.details);
                return (
                  <tr key={e.seq}>
                    <td style={td}>{e.seq}</td>
                    <td style={td}>{fmtTime(e.ts)}</td>
                    <td style={td}>{e.actor}</td>
                    <td style={td}><span style={badge(e.action.includes("denied") || e.action.includes("failed") ? "red" : "blue")}>{e.action}</span></td>
                    <td style={td}>{e.target}</td>
                    <td style={{ ...td, ...mono }} title={d}>{d.length > 70 ? d.slice(0, 70) + "…" : d}</td>
                    <td style={{ ...td, ...mono }} title={e.hash}>{e.hash.slice(0, 10)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {items.length === 0 && !err && <p style={muted}>Chưa có bản ghi nào.</p>}
        {next && <button style={{ ...btn, marginTop: 12 }} onClick={() => load(next)}>Tải thêm</button>}
      </section>
    </>
  );
}

export default function Page() {
  return (
    <main style={{ maxWidth: 1000, margin: "32px auto", padding: "0 24px" }}>
      <h1 style={{ marginBottom: 4 }}>Audit Log</h1>
      <p style={{ ...muted, marginTop: 0 }}>Nhật ký chỉ-thêm, chống sửa đổi (cần vai trò approver trở lên).</p>
      <Gate min="approver">{() => <AuditView />}</Gate>
    </main>
  );
}
