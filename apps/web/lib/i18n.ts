import { en } from "./en";
import { vi } from "./vi";

export type Lang = "vi" | "en";
export type Localized = { vi: string; en: string };

export const LANG_COOKIE = "aiops_lang";

export function parseLang(value: string | null | undefined): Lang | null {
  return value === "vi" || value === "en" ? value : null;
}

// The server renders <html lang>, so browser and server start from the same language.
let current: Lang = (typeof document === "undefined" ? null : parseLang(document.documentElement.lang)) ?? "vi";

/** Server rendering only: each request sets its language before the page components render. */
export function setLang(lang: Lang): void {
  current = lang;
}

export function getLang(): Lang {
  return current;
}

export function switchLang(lang: Lang): void {
  document.cookie = `${LANG_COOKIE}=${lang}; path=/; max-age=31536000; samesite=lax`;
  window.location.reload();
}

/** An unknown code such as "fact:exit_codes" still reads as words. */
function plain(key: string): string {
  const code = /^[a-z-]+:([a-z0-9_-]+)$/.exec(key);
  return code ? code[1].replaceAll("_", " ") : key;
}

/** Interface text. The English sentence is the key; lib/vi.ts holds the Vietnamese one. */
export function t(key: string, values?: Record<string, string | number>): string {
  const text = (current === "vi" ? vi[key] : undefined) ?? en[key] ?? plain(key);
  return values ? text.replace(/\{(\w+)\}/g, (match, name: string) => name in values ? String(values[name]) : match) : text;
}

/** A sentence for a stable API error code, or null when nobody has written one. */
export function codeText(code: string): string | null {
  const key = `error:${code}`;
  return key in en ? t(key) : null;
}

/** Text the API returns in both languages. */
export function pick(value: Localized | null | undefined): string {
  return value?.[current] ?? value?.en ?? "";
}

export function locale(): string {
  return current === "vi" ? "vi-VN" : "en-GB";
}

export function when(iso: string | null | undefined): string {
  const at = iso ? new Date(iso) : null;
  return at && !isNaN(at.getTime()) ? at.toLocaleString(locale(), { dateStyle: "short", timeStyle: "medium" }) : "—";
}

export function ago(iso: string | null | undefined, now = Date.now()): string {
  const seconds = iso ? Math.max(0, (now - Date.parse(iso)) / 1000) : NaN;
  if (isNaN(seconds)) return "—";
  if (seconds < 60) return t("just now");
  return t("{span} ago", { span: duration(seconds) });
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return t("{n} sec", { n: Math.round(seconds) });
  if (seconds < 3600) return t("{n} min", { n: Math.round(seconds / 60) });
  if (seconds < 86400) return t("{n} hr", { n: Math.round(seconds / 360) / 10 });
  return t("{n} days", { n: Math.round(seconds / 8640) / 10 });
}
