"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { authMode, getJson } from "../lib/auth";
import { getLang, switchLang, t, type Lang } from "../lib/i18n";
import { atLeast, useMe } from "../lib/useMe";

type Item = { href: string; label: string; min?: string; local?: boolean };
const groups: { label: string; items: Item[] }[] = [
  { label: "Monitor", items: [
    { href: "/now", label: "Overview" }, { href: "/services", label: "Services" }, { href: "/resources", label: "Resources" }, { href: "/usage", label: "CPU & memory" }, { href: "/incidents", label: "Incidents" }, { href: "/logs", label: "Error logs" },
    { href: "/changes", label: "Change timeline" }, { href: "/chat", label: "Ask AIOps", min: "operator" }] },
  { label: "Prevent", items: [
    { href: "/slo", label: "SLOs" }, { href: "/warnings", label: "Early warnings" }, { href: "/capacity", label: "Right-sizing" }, { href: "/posture", label: "Configuration check" }] },
  { label: "Respond", items: [
    { href: "/oncall", label: "On-call" }, { href: "/noise", label: "Alert noise" }, { href: "/approvals", label: "Approvals" }, { href: "/runbooks", label: "Runbooks" }, { href: "/memory", label: "Lessons learned" }] },
  { label: "Build", items: [
    { href: "/clusters", label: "Pods & logs" }, { href: "/explorer", label: "Workloads" }, { href: "/gitops", label: "GitOps PR", min: "operator" }, { href: "/iac", label: "Create infrastructure" }] },
  { label: "Review", items: [
    { href: "/reports", label: "Reports" }, { href: "/decisions", label: "Decisions" }, { href: "/finops", label: "Costs" }, { href: "/audit", label: "Audit", min: "approver" }] },
  { label: "Settings", items: [
    { href: "/learning", label: "Error detection" }, { href: "/llm", label: "AI provider" }, { href: "/alerts", label: "Alerts & channels", min: "admin" },
    { href: "/users", label: "Accounts", min: "admin", local: true }, { href: "/tools", label: "Secret scrubber" }] },
];

function Version({ signedIn }: { signedIn: boolean }) {
  const [version, setVersion] = useState("");
  useEffect(() => { if (signedIn) getJson<{ version: string }>("/api/version").then(r => setVersion(r.version)).catch(() => undefined); }, [signedIn]);
  return version ? <small className="ui-version">AIOps {version}</small> : null;
}

function LanguageSwitch() {
  const lang = getLang();
  return <div className="ui-lang" role="group" aria-label={t("Language")}>
    {(["vi", "en"] as Lang[]).map(code => <button key={code} type="button" lang={code} aria-pressed={lang === code}
      title={code === "vi" ? "Tiếng Việt" : "English"} onClick={() => { if (code !== lang) switchLang(code); }}>{code.toUpperCase()}</button>)}
  </div>;
}

export default function Nav() {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuToggle = useRef<HTMLButtonElement>(null);
  const s = useMe();
  const path = usePathname();
  const user = s.status === "loading" ? t("Checking session…") : s.status === "error" ? t("Session unverified") : s.me ? s.me.username : t("Signed out");
  const visible = (item: Item) => (!item.min || atLeast(s.me?.role, item.min)) && (!item.local || authMode() === "local");
  return <>
    <a className="skip-link" href="#main-content">{t("Skip to main content")}</a>
    <header className="ops-shell-header" onKeyDown={(event) => {
      if (menuOpen && event.key === "Escape") { setMenuOpen(false); menuToggle.current?.focus(); }
    }}>
      <div className="ops-masthead">
        <Link href="/now" className="ops-brand"><span className="ops-brand-mark" aria-hidden="true">⌁</span><span>AIOps</span></Link>
        <LanguageSwitch />
        <Link className="ops-identity" href="/" aria-current={path === "/" ? "page" : undefined}>
          <span className="ops-avatar" aria-hidden="true">{s.me?.username?.slice(0, 1).toUpperCase() || "○"}</span>
          <span>{user}<small>{s.me?.role ? t(`role:${s.me.role}`) : t("Account")}</small></span>
        </Link>
        <button ref={menuToggle} type="button" className="ops-menu-toggle" aria-expanded={menuOpen}
          aria-controls="main-navigation" onClick={() => setMenuOpen(open => !open)}>
          {menuOpen ? t("Close") : t("Menu")}
        </button>
      </div>
      <nav id="main-navigation" className="ops-nav" data-expanded={menuOpen} aria-label={t("Main navigation")}>
        {groups.map(group => <div className="ops-nav-group" key={group.label}>
          <span className="ops-nav-caption">{t(group.label)}</span>
          <div className="ops-nav-links">{group.items.filter(visible).map(({ href, label }) =>
            <Link key={href} href={href} prefetch={false} onClick={() => setMenuOpen(false)} aria-current={path === href ? "page" : undefined}>{t(label)}</Link>)}</div>
        </div>)}
        <Version signedIn={!!s.me} />
      </nav>
    </header>
  </>;
}
