"use client";
import { usePathname } from "next/navigation";
import { useMe } from "../lib/useMe";

const groups = [
  { label: "Quan sát", links: [["/now", "Now"], ["/explorer", "Explorer"], ["/incidents", "Incidents"], ["/decisions", "Decisions"], ["/clusters", "Clusters & logs"]] },
  { label: "Cloud", links: [["/finops", "FinOps"], ["/iac", "Terraform"]] },
  { label: "Kiểm soát", links: [["/approvals", "Approvals"], ["/gitops", "GitOps PR"], ["/runbooks", "Runbooks"], ["/alerts", "Alerts & on-call"], ["/audit", "Audit"], ["/tools", "Secret scrubber"], ["/llm", "AI gateway"]] },
];

export default function Nav() {
  const s = useMe();
  const path = usePathname();
  const user = s.status === "loading" ? "Đang kiểm tra phiên…" : s.status === "error" ? "Chưa xác minh được phiên" : s.me ? s.me.username : "Chưa đăng nhập";
  return <>
    <a className="skip-link" href="#main-content">Đến nội dung chính</a>
    <header className="ops-shell-header">
      <div className="ops-masthead">
        <a href="/explorer" className="ops-brand"><span className="ops-brand-mark" aria-hidden="true">⌁</span><span>AIOps <small>CONTROL PLANE</small></span></a>
        <a className="ops-identity" href="/" aria-current={path === "/" ? "page" : undefined}>
          <span className="ops-avatar" aria-hidden="true">{s.me?.username?.slice(0, 1).toUpperCase() || "○"}</span>
          <span>{user}<small>{s.me?.role ?? "Kết nối & SSO"}</small></span>
        </a>
      </div>
      <nav className="ops-nav" aria-label="Điều hướng chính">
        {groups.map(group => <div className="ops-nav-group" key={group.label}>
          <span className="ops-nav-caption">{group.label}</span>
          <div className="ops-nav-links">{group.links.map(([href, label]) => <a key={href} href={href} aria-current={path === href ? "page" : undefined}>{label}</a>)}</div>
        </div>)}
        <a className="ops-connection" href="/" aria-current={path === "/" ? "page" : undefined}>Kết nối <span aria-hidden="true">↗</span></a>
      </nav>
    </header>
  </>;
}
