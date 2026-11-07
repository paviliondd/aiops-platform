"use client";

import type { ReactNode } from "react";
import { atLeast, Me, useMe } from "../lib/useMe";
import { card } from "../lib/ui";

/** Chi hien noi dung khi da dang nhap va du vai tro (backend van tu kiem tra quyen - day chi la UX). */
export default function Gate({ min, children }: { min: string; children: (me: Me) => ReactNode }) {
  const s = useMe();
  if (s.status === "loading") return <section style={card}>Đang tải...</section>;
  if (s.status === "error") return <section style={{ ...card, color: "#ff8a8a" }}>{s.error}</section>;
  if (s.status === "anon" || !s.me)
    return (
      <section style={card}>
        Bạn chưa đăng nhập. <a href="/" style={{ color: "#8ab4ff" }}>Về trang chủ để đăng nhập SSO</a>.
      </section>
    );
  if (!atLeast(s.me.role, min))
    return (
      <section style={card}>
        Trang này cần vai trò tối thiểu <b>{min}</b>. Bạn đang là <b>{s.me.role ?? "không có vai trò"}</b>
        {" "}({s.me.username}).
      </section>
    );
  return <>{children(s.me)}</>;
}
