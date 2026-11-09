"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, apiRequest, errorText } from "../../lib/auth";
import { badge, btn, card, fmtTime, h2, mono, muted, td, th } from "../../lib/ui";
import Gate from "../Gate";

type Entry = {
  seq: number; ts: string; actor: string; action: string; target: string;
  details: unknown; prev_hash: string; hash: string;
};
const emptyFilters = { actor: "", action: "", since: "", until: "" };

type Verify = { ok: boolean; checked: number; head: string | null; bad_seq: number | null; reason: string | null };

function AuditView() {
  const [items, setItems] = useState<Entry[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [verify, setVerify] = useState<Verify | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState(emptyFilters);
  const [query, setQuery] = useState("");

  const load = useCallback(async (queryString: string, before?: number) => {
    setLoading(true);
    setErr(null);
    try {
      const r = await apiFetch(`/api/audit?limit=25&${queryString}${before ? `&before=${before}` : ""}`);
      if (r.status !== 200) throw new Error(errorText(r.status, r.body));
      const b = r.body as { items: Entry[]; next_before: number | null };
      setItems((prev) => (before ? [...prev, ...b.items] : b.items));
      setNext(b.next_before);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Không gọi được API");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load("");
  }, [load]);

  function applyFilters() {
    const params = new URLSearchParams();
    if (filters.actor.trim()) params.set("actor", filters.actor.trim());
    if (filters.action.trim()) params.set("action", filters.action.trim());
    if (filters.since) params.set("since", new Date(filters.since).toISOString());
    if (filters.until) params.set("until", new Date(filters.until).toISOString());
    const nextQuery = params.toString();
    setQuery(nextQuery);
    setItems([]);
    setNext(null);
    void load(nextQuery);
  }

  async function download() {
    setLoading(true);
    setErr(null);
    try {
      const response = await apiRequest(`/api/audit/export?${query}`);
      if (!response.ok) throw new Error(errorText(response.status, await response.json()));
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "aiops-audit.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Không tải được báo cáo.");
    } finally {
      setLoading(false);
    }
  }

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
        <form onSubmit={(e) => { e.preventDefault(); applyFilters(); }} className="ops-filters">
          <label>Người thực hiện<input maxLength={200} value={filters.actor} onChange={(e) => setFilters({ ...filters, actor: e.target.value })} /></label>
          <label>Hành động<input maxLength={150} placeholder="deployment.rollout" value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })} /></label>
          <label>Từ giờ địa phương<input type="datetime-local" value={filters.since} onChange={(e) => setFilters({ ...filters, since: e.target.value })} /></label>
          <label>Đến trước giờ địa phương<input type="datetime-local" value={filters.until} onChange={(e) => setFilters({ ...filters, until: e.target.value })} /></label>
          <button style={btn} disabled={loading}>Lọc</button>
          <button type="button" style={btn} disabled={loading} onClick={() => void download()}>Tải JSON · tối đa 200 bản ghi</button>
        </form>
        {err && <p role="alert" style={{ color: "#ff8a8a" }}>{err}</p>}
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
        {items.length === 0 && !err && !loading && <p style={muted}>Chưa có bản ghi nào.</p>}
        {next && <button style={{ ...btn, marginTop: 12 }} disabled={loading} onClick={() => void load(query, next)}>Tải thêm</button>}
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
