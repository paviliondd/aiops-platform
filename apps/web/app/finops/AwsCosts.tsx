"use client";

import { useEffect, useMemo, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { displayCost, formatUnits, reconcileAwsSnapshot } from "../../lib/finops";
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
type AiExplanation = {
  summary: string;
  key_drivers: { service: string; direction: string; observation: string }[];
  assumptions: string[];
  missing_evidence: string[];
};

export default function AwsCosts({ admin, canAsk = false }: { admin: boolean; canAsk?: boolean }) {
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [scope, setScope] = useState("");
  const [month, setMonth] = useState("");
  const [compare, setCompare] = useState("");
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState("");
  const [explaining, setExplaining] = useState(false);
  const [aiResult, setAiResult] = useState<AiExplanation | null>(null);
  const [aiError, setAiError] = useState("");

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
    setAiResult(null);
    setAiError("");
  }

  async function load(method: "GET" | "POST") {
    setBusy(true);
    setSnapshot(null);
    setMessage("");
    setAiResult(null);
    setAiError("");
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

  const reconciled = useMemo(() => {
    if (!snapshot || snapshot.periods.length !== 2) return null;
    try {
      return reconcileAwsSnapshot(snapshot);
    } catch {
      return null;
    }
  }, [snapshot]);

  async function askAi() {
    if (!reconciled || reconciled.total === null || reconciled.previous === null || reconciled.delta === null) return;
    setExplaining(true);
    setAiError("");
    setAiResult(null);
    try {
      const top = reconciled.drivers.slice(0, 19);
      const rest = reconciled.drivers.slice(19);
      const drivers = top.map((d) => ({
        service: d.service,
        current: formatUnits(d.current),
        before: formatUnits(d.before),
        delta: formatUnits(d.delta ?? 0),
      }));
      if (rest.length) {
        const rc = rest.reduce((s, d) => s + d.current, 0);
        const rb = rest.reduce((s, d) => s + d.before, 0);
        const rd = rest.reduce((s, d) => s + (d.delta ?? 0), 0);
        drivers.push({
          service: "Các dịch vụ còn lại",
          current: formatUnits(rc),
          before: formatUnits(rb),
          delta: formatUnits(rd),
        });
      }
      const res = await apiFetch("/api/finops/explain", "POST", {
        source: "aws",
        month: reconciled.month,
        compare: reconciled.compare,
        currency: reconciled.currency,
        total: formatUnits(reconciled.total),
        previous: formatUnits(reconciled.previous),
        delta: formatUnits(reconciled.delta),
        drivers,
        question,
      });
      if (res.status !== 200) throw new Error(errorText(res.status, res.body));
      setAiResult(res.body as AiExplanation);
    } catch (e) {
      setAiError(e instanceof Error ? e.message : "Không lấy được giải thích từ AI.");
    } finally {
      setExplaining(false);
    }
  }

  const canLoad = Boolean(registry?.transport_enabled && scope && month && compare && !busy);
  const money = (units: number | null) =>
    units === null || !reconciled ? "Chưa có dữ liệu" : displayCost(units, reconciled.currency);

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
          {reconciled && (
            <div className="now-metrics" style={{ marginTop: "1rem" }}>
              <article className="now-metric">
                <div className="ops-eyebrow">Chi phí AWS · {reconciled.month}</div>
                <strong className="finops-money">{money(reconciled.total)}</strong>
                <small>{reconciled.estimated ? "Kỳ có đánh dấu ước tính" : "Snapshot đã chốt"}</small>
              </article>
              <article className="now-metric">
                <div className="ops-eyebrow">Thay đổi · {reconciled.compare}</div>
                <strong className="finops-money">
                  {reconciled.delta !== null && reconciled.delta > 0 ? "+" : ""}{money(reconciled.delta)}
                </strong>
                <small>
                  {reconciled.change_percent === null ? "Tỷ lệ không xác định" : `${reconciled.change_percent.toFixed(2)}%`} · kỳ trước {money(reconciled.previous)}
                </small>
              </article>
            </div>
          )}
          {reconciled && reconciled.delta !== null && !!reconciled.drivers.length && (
            <section className="ops-panel" style={{ marginTop: "1rem" }}>
              <h2>Waterfall biến động theo dịch vụ AWS</h2>
              {reconciled.drivers.slice(0, 10).map((d) => (
                <div className="finops-waterfall-row" key={d.service}>
                  <span>{d.service}</span>
                  <span>
                    {money(d.before)} → {money(d.current)} ({(d.delta ?? 0) > 0 ? "+" : ""}{money(d.delta)})
                  </span>
                </div>
              ))}
            </section>
          )}
          {canAsk && reconciled && reconciled.delta !== null && (
            <section className="ops-panel" style={{ marginTop: "1rem" }}>
              <h2>Trợ lý FinOps AI (Read-only)</h2>
              <form onSubmit={(e) => { e.preventDefault(); void askAi(); }}>
                <div className="ops-filters">
                  <label style={{ flex: 1 }}>Câu hỏi cụ thể (tùy chọn)
                    <input value={question} maxLength={500} disabled={explaining}
                           placeholder="Ví dụ: Dịch vụ AWS nào đóng góp lớn nhất vào chênh lệch?"
                           onChange={(e) => setQuestion(e.target.value)} />
                  </label>
                </div>
                <button className="ops-button" disabled={explaining}>
                  {explaining ? "Đang phân tích…" : "Giải thích biến động AWS"}
                </button>
              </form>
              {aiError && <p role="alert" className="ops-callout">{aiError}</p>}
              {aiResult && (
                <div className="ops-callout">
                  <p><strong>Tóm tắt:</strong> {aiResult.summary}</p>
                  <ul>
                    {aiResult.key_drivers.map((d) => (
                      <li key={d.service}><strong>{d.service}</strong> ({d.direction}): {d.observation}</li>
                    ))}
                  </ul>
                  {aiResult.missing_evidence.length > 0 && (
                    <p className="ops-subtle">Bằng chứng cần bổ sung: {aiResult.missing_evidence.join("; ")}</p>
                  )}
                </div>
              )}
            </section>
          )}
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
