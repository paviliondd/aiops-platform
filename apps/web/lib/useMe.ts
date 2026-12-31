"use client";

import { useEffect, useState } from "react";
import { apiFetch, errorText, getAccessToken } from "./auth";
import { t } from "./i18n";

export type Me = { username: string; email: string | null; roles: string[]; role: string | null; scopes?: Record<string, string[]> | null };

export const RANK: Record<string, number> = { viewer: 1, operator: 2, approver: 3, admin: 4 };

export function atLeast(role: string | null | undefined, min: string): boolean {
  return (RANK[role ?? ""] ?? 0) >= (RANK[min] ?? 99);
}

type State = { status: "loading" | "anon" | "ready" | "error" | "must_change"; me: Me | null; error?: string };

async function load(): Promise<State> {
  if (!getAccessToken()) return { status: "anon", me: null };
  try {
    const r = await apiFetch("/api/me");
    if (r.status === 200) return { status: "ready", me: r.body as Me };
    if (r.status === 401) return { status: "anon", me: null };
    const code = (r.body as { detail?: { code?: string } } | null)?.detail?.code;
    if (code === "password_change_required") return { status: "must_change", me: null };
    return { status: "error", me: null, error: errorText(r.status, r.body) };
  } catch {
    return { status: "error", me: null, error: t("Could not reach the API.") };
  }
}

// Navigation and page gate ask at the same moment; one request answers both.
let pending: Promise<State> | null = null;

export function useMe(): State {
  const [state, setState] = useState<State>({ status: "loading", me: null });
  useEffect(() => {
    let alive = true;
    pending ??= load().finally(() => setTimeout(() => { pending = null; }, 2000));
    pending.then((value) => { if (alive) setState(value); });
    return () => { alive = false; };
  }, []);
  return state;
}
