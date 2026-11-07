"use client";

import { useEffect, useState } from "react";
import { apiFetch, getAccessToken } from "./auth";

export type Me = { username: string; email: string | null; roles: string[]; role: string | null };

export const RANK: Record<string, number> = { viewer: 1, operator: 2, approver: 3, admin: 4 };

export function atLeast(role: string | null | undefined, min: string): boolean {
  return (RANK[role ?? ""] ?? 0) >= (RANK[min] ?? 99);
}

type State = { status: "loading" | "anon" | "ready" | "error"; me: Me | null; error?: string };

export function useMe(): State {
  const [state, setState] = useState<State>({ status: "loading", me: null });
  useEffect(() => {
    let alive = true;
    (async () => {
      if (!getAccessToken()) return alive && setState({ status: "anon", me: null });
      try {
        const r = await apiFetch("/api/me");
        if (!alive) return;
        if (r.status === 200) setState({ status: "ready", me: r.body as Me });
        else if (r.status === 401) setState({ status: "anon", me: null });
        else setState({ status: "error", me: null, error: `HTTP ${r.status}` });
      } catch {
        if (alive) setState({ status: "error", me: null, error: "Không gọi được API (kiểm tra container api)" });
      }
    })();
    return () => {
      alive = false;
    };
  }, []);
  return state;
}
