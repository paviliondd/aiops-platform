"use client";

import { useEffect, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { btn, card, input, td, th } from "../../lib/ui";

type Scope = { id: string };
type Registry = { items: Scope[]; transport_enabled: boolean };
type Snapshot = {
  scope_id: string;
  currency: string | null;
  cost_basis: string;
  collected_at: string;
  periods: {
    month: string;
    total: string | null;
    estimated: boolean;
    services: { service: string; amount: string }[];
  }[];
};

export default function AwsCosts({ admin }: { admin: boolean }) {
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [scope, setScope] = useState("");
  const [month, setMonth] = useState("");
  const [compare, setCompare] = useState("");
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch("/api/cloud/aws/billing-scopes")
      .then((result) => {
        if (!active) return;
        if (result.status === 200) setRegistry(result.body as Registry);
        else setMessage(errorText(result.status, result.body));
      })
      .catch(() => { if (active) setMessage("Không đọc được cấu hình AWS."); });
    return () => { active = false; };
  }, []);

  function change(setter: (value: string) => void, value: string) {
    setter(value);
    setSnapshot(null);
    setMessage("");
  }

  async function load(method: "GET" | "POST") {
    setBusy(true);
    setSnapshot(null);
    setMessage("");
    try {
      const query = new URLSearchParams({ month, compare });
      const result = await apiFetch(
        `/api/cloud/aws/billing-scopes/${encodeURIComponent(scope)}/snapshot?${query}`, method,
      );
      if (result.status === 200) {
        setSnapshot(result.body as Snapshot);
      } else if (result.status === 404) {
        setMessage("Chưa có snapshot khả dụng trong phạm vi và kỳ đã chọn.");
      } else {
        setMessage(errorText(result.status, result.body));
      }
    } catch {
      setMessage("Không đọc được dữ liệu FinOps.");
    } finally {
      setBusy(false);
    }
  }

  function exportSnapshot(value: Snapshot) {
    const blob = new Blob([JSON.stringify(value, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `aiops-aws-cost-${value.scope_id}-${month}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const canLoad = Boolean(registry?.transport_enabled && scope && month && compare && !busy);
  return (
    <section style={card}>
      <h1>Chi phí AWS</h1>
      <p>Chọn Billing View được cấp quyền và hai tháng liền kề đã kết thúc.</p>
      {registry && !registry.transport_enabled && <p>AWS đang tắt trên máy chủ.</p>}
      {registry && !registry.items.length && <p>Tài khoản này chưa được cấp Billing View.</p>}
      {!registry && !message && <p>Đang tải phạm vi…</p>}
      {!!registry?.items.length && (
        <>
          <div className="ops-filters">
            <label>Billing View
              <select style={input} value={scope} disabled={busy} onChange={(e) => change(setScope, e.target.value)}>
                <option value="">Chọn phạm vi</option>
                {registry.items.map(({ id }) => <option key={id} value={id}>{id}</option>)}
              </select>
            </label>
            <label>Tháng báo cáo
              <input style={input} type="month" value={month} disabled={busy}
                     onChange={(e) => change(setMonth, e.target.value)} />
            </label>
            <label>Tháng so sánh
              <input style={input} type="month" value={compare} disabled={busy}
                     onChange={(e) => change(setCompare, e.target.value)} />
            </label>
          </div>
          <button style={btn} disabled={!canLoad} onClick={() => load("GET")}>Đọc snapshot</button>
          {admin && (
            <>
              <button style={btn} disabled={!canLoad} onClick={() => load("POST")}>Làm mới từ AWS</button>
              <p>Yêu cầu làm mới dùng snapshot còn hạn nếu có. Khi cần truy vấn AWS, tài khoản AWS có thể chịu phí.</p>
            </>
          )}
        </>
      )}
      {busy && <p role="status">Đang đọc dữ liệu…</p>}
      {message && <p role="alert">{message}</p>}
      {snapshot && (
        <>
          <p>{snapshot.scope_id} · {snapshot.cost_basis} · {snapshot.currency ?? "Chưa rõ currency"}</p>
          <p>Thời điểm thu thập {new Date(snapshot.collected_at).toLocaleString("vi-VN")}</p>
          <button style={btn} onClick={() => exportSnapshot(snapshot)}>Xuất JSON</button>
          {snapshot.periods.map((period) => (
            <section key={period.month}>
              <h2>{period.month}</h2>
              <p>Tổng {period.total ?? "chưa có dữ liệu"} {period.total !== null ? snapshot.currency : ""}</p>
              {period.estimated && <p>AWS đánh dấu kỳ này là ước tính.</p>}
              {!!period.services.length && (
                <table style={{ width: "100%", overflowWrap: "anywhere" }}>
                  <thead><tr><th style={th}>Dịch vụ</th><th style={th}>Chi phí {snapshot.currency}</th></tr></thead>
                  <tbody>{period.services.map((service, index) => (
                    <tr key={index}><td style={td}>{service.service}</td><td style={td}>{service.amount}</td></tr>
                  ))}</tbody>
                </table>
              )}
            </section>
          ))}
        </>
      )}
    </section>
  );
}
