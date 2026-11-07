import AuthPanel from "./AuthPanel";

// Server component chay trong container web: phai goi API qua ten dich vu Docker (API_INTERNAL_URL),
// khong dung localhost (o trong container, localhost la chinh container web).
const API_URL =
  process.env.API_INTERNAL_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  "http://localhost:8000";

type Ready = { status: string; checks: Record<string, boolean> } | null;

async function getReady(): Promise<Ready> {
  try {
    const res = await fetch(`${API_URL}/ready`, { cache: "no-store" });
    return await res.json();
  } catch {
    return null;
  }
}

export const dynamic = "force-dynamic";

export default async function Home() {
  const ready = await getReady();

  return (
    <main style={{ maxWidth: 720, margin: "64px auto", padding: "0 24px" }}>
      <h1 style={{ marginBottom: 4 }}>AIOps Platform</h1>
      <p style={{ opacity: 0.7, marginTop: 0 }}>
        K8s AIOps &amp; Multi-Cloud ChatOps control panel
      </p>

      <AuthPanel />

      <section
        style={{
          marginTop: 24,
          padding: 20,
          borderRadius: 12,
          background: "#141b34",
          border: "1px solid #232c4d",
        }}
      >
        <h2 style={{ marginTop: 0, fontSize: 18 }}>Trạng thái hệ thống</h2>
        {ready === null ? (
          <p>API không phản hồi tại {API_URL}</p>
        ) : (
          <ul style={{ paddingLeft: 18 }}>
            <li>API: {ready.status}</li>
            {Object.entries(ready.checks).map(([name, ok]) => (
              <li key={name}>
                {name}: {ok ? "OK" : "Lỗi"}
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}
