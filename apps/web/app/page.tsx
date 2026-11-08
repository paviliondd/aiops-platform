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
    <main className="ops-workspace connection-page">
      <header className="ops-heading">
        <div><div className="ops-eyebrow">WORKSPACE / CONNECTION</div>
          <h1>Vận hành từ một nơi.</h1>
          <p>Quan sát Kubernetes, điều tra sự cố và xem xét thay đổi trong cùng workspace.</p>
        </div>
        <span className="ops-preview">Mọi thay đổi cần phê duyệt</span>
      </header>
      <div className="connection-grid">
        <div><AuthPanel /></div>
        <section className="ops-panel connection-health" aria-labelledby="health-title">
          <div className="ops-eyebrow">PLATFORM / READINESS</div>
          <h2 id="health-title">Trạng thái hệ thống</h2>
          <p className="ops-subtle">Kiểm tra kết nối dịch vụ tại thời điểm tải trang.</p>
          {ready === null ? <div className="ops-callout">Chưa kết nối được API. Không có dữ liệu để xác nhận trạng thái dịch vụ.</div> : <>
            <div className="connection-service"><span>API</span><span className={ready.status === "ready" ? "coverage-ok" : "coverage-missing"}>{ready.status}</span></div>
            {Object.entries(ready.checks).map(([name, ok]) => <div className="connection-service" key={name}><span>{name}</span><span className={ok ? "coverage-ok" : "coverage-missing"}>{ok ? "Sẵn sàng" : "Cần kiểm tra"}</span></div>)}
          </>}
          <a className="ops-link connection-refresh" href="/">Kiểm tra lại <span aria-hidden="true">↻</span></a>
        </section>
      </div>
      <section className="connection-destinations" aria-label="Bắt đầu điều tra">
        {[["01", "/explorer", "Khám phá workload", "Xem controller, tài nguyên và revision trong namespace được cấp quyền."], ["02", "/incidents", "Điều tra sự cố", "Tìm kiếm incident, đối chiếu evidence và theo dõi observation timeline."], ["03", "/approvals", "Xem xét thay đổi", "Kiểm tra đề xuất và trạng thái phê duyệt trước khi thực thi."]].map(([number, href, title, copy]) => <a key={href} href={href}><span className="ops-eyebrow">{number} / WORKFLOW</span><h2>{title}<span aria-hidden="true">↗</span></h2><p>{copy}</p></a>)}
      </section>
      <footer className="ops-footer"><span>AIOps · Kubernetes operations workspace</span><span>Quyền truy cập được kiểm tra phía server</span></footer>
    </main>
  );
}
