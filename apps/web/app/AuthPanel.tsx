"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, getAccessToken, logout, startLogin } from "../lib/auth";

type Me = { username: string; email: string | null; roles: string[]; role: string | null };
type Result = { status: number; body: unknown } | null;

const card = {
  marginTop: 24,
  padding: 20,
  borderRadius: 12,
  background: "#141b34",
  border: "1px solid #232c4d",
} as const;

const btn = {
  padding: "8px 14px",
  borderRadius: 8,
  border: "1px solid #3a4780",
  background: "#1d2750",
  color: "#e6e9f2",
  cursor: "pointer",
  marginRight: 8,
  marginBottom: 8,
} as const;

const TESTS: { label: string; need: string; path: string; method: "GET" | "POST" }[] = [
  { label: "Đọc dữ liệu", need: "viewer", path: "/api/secure/read", method: "GET" },
  { label: "Hành động GHI (Approve)", need: "approver", path: "/api/secure/write", method: "POST" },
  { label: "Quản trị hệ thống", need: "admin", path: "/api/secure/admin", method: "GET" },
];

export default function AuthPanel() {
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, Result>>({});

  const load = useCallback(async () => {
    if (!getAccessToken()) {
      setMe(null);
      setReady(true);
      return;
    }
    const r = await apiFetch("/api/me");
    if (r.status === 200) setMe(r.body as Me);
    else setErr(`Không lấy được thông tin người dùng (HTTP ${r.status})`);
    setReady(true);
  }, []);

  useEffect(() => {
    load().catch(() => {
      setErr("Không gọi được API. Kiểm tra container api và CORS.");
      setReady(true);
    });
  }, [load]);

  async function run(t: (typeof TESTS)[number]) {
    try {
      const r = await apiFetch(t.path, t.method);
      setResults((p) => ({ ...p, [t.path]: r }));
    } catch {
      setResults((p) => ({ ...p, [t.path]: { status: 0, body: "Không gọi được API" } }));
    }
  }

  if (!ready) return <section style={card}>Đang tải...</section>;

  if (!me) {
    return (
      <section style={card}>
        <h2 style={{ marginTop: 0, fontSize: 18 }}>Đăng nhập</h2>
        {err && <p style={{ color: "#ff8a8a" }}>{err}</p>}
        <p style={{ opacity: 0.8 }}>Đăng nhập bằng SSO (Keycloak) để sử dụng hệ thống.</p>
        <button style={btn} onClick={() => startLogin()}>
          Đăng nhập SSO
        </button>
      </section>
    );
  }

  return (
    <>
      <section style={card}>
        <h2 style={{ marginTop: 0, fontSize: 18 }}>Người dùng</h2>
        <p style={{ margin: "4px 0" }}>
          <b>{me.username}</b> {me.email ? `(${me.email})` : ""}
        </p>
        <p style={{ margin: "4px 0" }}>
          Vai trò cao nhất:{" "}
          <span
            style={{
              padding: "2px 10px",
              borderRadius: 999,
              background: "#2b3a78",
              border: "1px solid #3a4780",
            }}
          >
            {me.role ?? "không có vai trò"}
          </span>
        </p>
        <button style={{ ...btn, marginTop: 12 }} onClick={() => logout()}>
          Đăng xuất
        </button>
      </section>

      <section style={card}>
        <h2 style={{ marginTop: 0, fontSize: 18 }}>Thử phân quyền</h2>
        <p style={{ opacity: 0.8, marginTop: 0 }}>
          Bấm từng nút để xem API cho phép (200) hay từ chối (403) theo vai trò của bạn.
        </p>
        {TESTS.map((t) => {
          const r = results[t.path];
          const ok = r?.status === 200;
          return (
            <div key={t.path} style={{ marginBottom: 12 }}>
              <button style={btn} onClick={() => run(t)}>
                {t.label}
              </button>
              <span style={{ opacity: 0.7 }}>cần vai trò ≥ {t.need}</span>
              {r && (
                <div
                  style={{
                    marginTop: 6,
                    padding: "8px 12px",
                    borderRadius: 8,
                    background: ok ? "#10331f" : "#3a1717",
                    border: `1px solid ${ok ? "#1f6b3b" : "#7a2a2a"}`,
                    fontFamily: "ui-monospace, Menlo, monospace",
                    fontSize: 13,
                  }}
                >
                  HTTP {r.status} — {JSON.stringify(r.body)}
                </div>
              )}
            </div>
          );
        })}
      </section>
    </>
  );
}
