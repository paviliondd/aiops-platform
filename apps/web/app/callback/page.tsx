"use client";

import { useEffect, useRef, useState } from "react";
import { handleCallback } from "../../lib/auth";

export default function Callback() {
  const [error, setError] = useState<string | null>(null);

  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    handleCallback()
      .then(() => window.location.replace("/"))
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <main style={{ maxWidth: 720, margin: "64px auto", padding: "0 24px" }}>
      {error ? (
        <>
          <h2>Dang nhap that bai</h2>
          <p style={{ color: "#ff8a8a" }}>{error}</p>
          <a href="/" style={{ color: "#8ab4ff" }}>
            Ve trang chu
          </a>
        </>
      ) : (
        <p>Dang hoan tat dang nhap...</p>
      )}
    </main>
  );
}
