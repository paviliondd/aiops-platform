// Style dung chung cho cac trang (khong dung thu vien CSS de giu build nhe).
import type { CSSProperties } from "react";
import { locale } from "./i18n";

export const card: CSSProperties = {
  marginTop: 20, padding: 20, borderRadius: 12, background: "#11171e", border: "1px solid #29333e",
};
export const btn: CSSProperties = {
  padding: "7px 13px", borderRadius: 8, border: "1px solid #35434e", background: "#1b2832",
  color: "#e4e9ee", cursor: "pointer", marginRight: 8, marginBottom: 6, fontSize: 14,
};
export const btnPrimary: CSSProperties = { ...btn, color: "#12241c", background: "#9bdfbf", border: "1px solid #9bdfbf" };
export const btnDanger: CSSProperties = { ...btn, background: "#4a1d24", border: "1px solid #7a2a35" };
export const input: CSSProperties = {
  width: "100%", boxSizing: "border-box", padding: 10, borderRadius: 8, border: "1px solid #35434e",
  background: "#0d141c", color: "#e4e9ee", fontSize: 14, fontFamily: "inherit",
};
export const mono: CSSProperties = { fontFamily: "ui-monospace, Menlo, Consolas, monospace", fontSize: 13 };
export const muted: CSSProperties = { opacity: 0.7 };
export const h2: CSSProperties = { marginTop: 0, fontSize: 18 };
export const th: CSSProperties = { textAlign: "left", padding: "6px 8px", borderBottom: "1px solid #29333e", opacity: 0.7, fontWeight: 600 };
export const td: CSSProperties = { padding: "6px 8px", borderBottom: "1px solid #27313b", verticalAlign: "top" };

export function badge(color: "green" | "red" | "yellow" | "blue" | "gray"): CSSProperties {
  const map = {
    green: ["#10331f", "#1f6b3b"], red: ["#3a1717", "#7a2a2a"], yellow: ["#3a3012", "#7a6a1f"],
    blue: ["#1a2650", "#35434e"], gray: ["#222838", "#3a4252"],
  } as const;
  const [bg, bd] = map[color];
  return { padding: "2px 10px", borderRadius: 999, background: bg, border: `1px solid ${bd}`, fontSize: 12, whiteSpace: "nowrap" };
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleString(locale());
}
