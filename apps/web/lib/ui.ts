// Style dung chung cho cac trang (khong dung thu vien CSS de giu build nhe).
import type { CSSProperties } from "react";
import { locale } from "./i18n";

export const card: CSSProperties = {
  marginTop: 20, padding: 20, borderRadius: 12, background: "var(--raised)", border: "1px solid var(--line)",
};
export const btn: CSSProperties = {
  padding: "7px 13px", borderRadius: 8, border: "1px solid var(--line-strong)", background: "var(--hover)",
  color: "var(--text)", cursor: "pointer", marginRight: 8, marginBottom: 6, fontSize: 14,
};
export const btnPrimary: CSSProperties = { ...btn, color: "var(--on-accent)", background: "var(--accent)", border: "1px solid var(--accent)" };
export const btnDanger: CSSProperties = { ...btn, background: "var(--bad-soft)", border: "1px solid var(--bad-line)" };
export const input: CSSProperties = {
  width: "100%", boxSizing: "border-box", padding: 10, borderRadius: 8, border: "1px solid var(--line-strong)",
  background: "var(--bg)", color: "var(--text)", fontSize: 14, fontFamily: "inherit",
};
export const mono: CSSProperties = { fontFamily: "var(--mono)", fontSize: 13 };
export const muted: CSSProperties = { color: "var(--muted)" };
export const h2: CSSProperties = { marginTop: 0, fontSize: 18 };
export const th: CSSProperties = { textAlign: "left", padding: "6px 8px", borderBottom: "1px solid var(--line)", color: "var(--muted)", fontWeight: 500 };
export const td: CSSProperties = { padding: "6px 8px", borderBottom: "1px solid var(--line)", verticalAlign: "top" };

export function badge(color: "green" | "red" | "yellow" | "blue" | "gray"): CSSProperties {
  const map = {
    green: ["var(--good-soft)", "var(--good-line)"], red: ["var(--bad-soft)", "var(--bad-line)"], yellow: ["var(--warn-soft)", "var(--warn-line)"],
    blue: ["var(--accent-soft)", "var(--line-strong)"], gray: ["var(--hover)", "var(--line-strong)"],
  } as const;
  const [bg, bd] = map[color];
  return { padding: "2px 10px", borderRadius: 999, background: bg, border: `1px solid ${bd}`, fontSize: 12, whiteSpace: "nowrap" };
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleString(locale());
}
