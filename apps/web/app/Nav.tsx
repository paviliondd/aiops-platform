"use client";
import { useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useMe } from "../lib/useMe";

const groups = [
  { label: "Operations", links: [["/now", "Overview"], ["/explorer", "Explorer"], ["/incidents", "Incidents"], ["/decisions", "Decisions"], ["/clusters", "Clusters & logs"]] },
  { label: "Cloud", links: [["/finops", "FinOps"], ["/iac", "IaC"]] },
  { label: "Governance", links: [["/approvals", "Approvals"], ["/gitops", "GitOps PR"], ["/runbooks", "Runbooks"], ["/alerts", "Alerts & on-call"], ["/audit", "Audit"], ["/tools", "Secret scrubber"], ["/llm", "AI gateway"]] },
];

export default function Nav() {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuToggle = useRef<HTMLButtonElement>(null);
  const s = useMe();
  const path = usePathname();
  const user = s.status === "loading" ? "Checking session…" : s.status === "error" ? "Session unverified" : s.me ? s.me.username : "Signed out";
  return <>
    <a className="skip-link" href="#main-content">Skip to main content</a>
    <header className="ops-shell-header"
      onKeyDown={(event) => {
          if (menuOpen && event.key === "Escape") {
            setMenuOpen(false);
            menuToggle.current?.focus();
          }
        }}>
      <div className="ops-masthead">
        <a href="/now" className="ops-brand"><span className="ops-brand-mark" aria-hidden="true">⌁</span><span>AIOps </span></a>
        <Link className="ops-identity" href="/" aria-current={path === "/" ? "page" : undefined}>
          <span className="ops-avatar" aria-hidden="true">{s.me?.username?.slice(0, 1).toUpperCase() || "○"}</span>
          <span>{user}<small>Connections</small></span>
        </Link>
      </div>
      <button ref={menuToggle} type="button" className="ops-menu-toggle" aria-expanded={menuOpen}
        aria-controls="main-navigation" onClick={() => setMenuOpen(open => !open)}>
        {menuOpen ? "Close navigation" : "Open navigation"}
      </button>
      <nav id="main-navigation" className="ops-nav" data-expanded={menuOpen} aria-label="Main navigation">
        {groups.map(group => <div className="ops-nav-group" key={group.label}>
          <span className="ops-nav-caption">{group.label}</span>
          <div className="ops-nav-links">{group.links.map(([href, label]) => <Link key={href} href={href} prefetch={false} onClick={() => setMenuOpen(false)} aria-current={path === href ? "page" : undefined}>{label}</Link>)}</div>
        </div>)}
      </nav>
    </header>
  </>;
}
