"use client";
import { usePathname } from "next/navigation";
import { useMe } from "../lib/useMe";
const links = [["/explorer", "Explorer"], ["/incidents", "Incidents"], ["/clusters", "Clusters & logs"], ["/", "Connection"], ["/approvals", "Approvals"], ["/audit", "Audit"], ["/tools", "Secret scrubber"], ["/llm", "AI gateway"]];
export default function Nav() {
  const s = useMe();
  const path = usePathname();
  return <nav className="ops-nav" aria-label="Main navigation"><a href="/explorer" className="ops-brand"><span className="ops-brand-mark">⌁</span>AIOps<span style={{color:"#718295",fontWeight:400}}> / </span></a><div className="ops-nav-links">{links.map(([href,label]) => <a key={href} href={href} aria-current={path === href ? "page" : undefined}>{label}</a>)}</div><span className="ops-user">{s.me ? `${s.me.username} · ${s.me.role ?? "no role"}` : "Not signed in"}</span></nav>;
}
