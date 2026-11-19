"use client";

import type { ReactNode } from "react";
import { atLeast, Me, useMe } from "../lib/useMe";
import { card } from "../lib/ui";

/** Chi hien noi dung khi da dang nhap va du vai tro (backend van tu kiem tra quyen - day chi la UX). */
export default function Gate({ min, children }: { min: string; children: (me: Me) => ReactNode }) {
  const s = useMe();
  if (s.status === "loading") return <section style={card} role="status">Loading…</section>;
  if (s.status === "error") return <section style={{ ...card, color: "#ff8a8a" }} role="alert">{s.error}</section>;
  if (s.status === "anon" || !s.me)
    return (
      <section style={card}>
        Sign in to continue. <a href="/" style={{ color: "#8ab4ff" }}>Return home to sign in with SSO</a>.
      </section>
    );
  if (!atLeast(s.me.role, min))
    return (
      <section style={card}>
        Required role: <b>{min}</b>. Your role: <b>{s.me.role ?? "no assigned role"}</b>
        {" "}({s.me.username}).
      </section>
    );
  return <>{children(s.me)}</>;
}
