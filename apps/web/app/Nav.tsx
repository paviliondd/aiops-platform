"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { authMode, getJson } from "../lib/auth";
import { getLang, switchLang, t, type Lang } from "../lib/i18n";
import { currentTheme, setTheme, THEMES, type Theme } from "../lib/theme";
import { atLeast, useMe } from "../lib/useMe";
import { Icon } from "./icons";
import Jump from "./Jump";

// everywhere: needs every cluster (AWS belongs to none). everything: closed to people whose team limits them to some namespaces.
export type Item = { href: string; label: string; min?: string; local?: boolean; icon?: string; everywhere?: boolean; everything?: boolean };
// What people open every day stays in view. The rest follows the four stages of an incident and opens on demand.
const daily: Item[] = [{ href: "/now", label: "Overview", icon: "overview" }, { href: "/incidents", label: "Incidents", icon: "incidents" }, { href: "/approvals", label: "Approvals", icon: "approvals" }, { href: "/chat", label: "Ask AIOps", min: "operator", icon: "chat" }];
const groups: { id: string; label: string; items: Item[] }[] = [
  { id: "detect", label: "Detect", items: [
    { href: "/services", label: "Services" }, { href: "/resources", label: "Resources" }, { href: "/usage", label: "CPU & memory" }, { href: "/logs", label: "Error logs" },
    { href: "/warnings", label: "Early warnings" }, { href: "/slo", label: "SLOs" }, { href: "/aws", label: "AWS", everywhere: true }, { href: "/coverage", label: "Coverage" }] },
  { id: "analyze", label: "Analyze", items: [
    { href: "/changes", label: "Change timeline" }, { href: "/clusters", label: "Pods & logs" }, { href: "/explorer", label: "Workloads" }, { href: "/memory", label: "Lessons learned" }] },
  { id: "resolve", label: "Resolve", items: [
    { href: "/oncall", label: "On-call" }, { href: "/runbooks", label: "Runbooks" }, { href: "/gitops", label: "GitOps PR", min: "operator" }, { href: "/iac", label: "Create infrastructure" }] },
  { id: "improve", label: "Improve", items: [
    { href: "/reports", label: "Reports" }, { href: "/capacity", label: "Right-sizing" }, { href: "/posture", label: "Configuration check" }, { href: "/finops", label: "Costs" },
    { href: "/audit", label: "Audit", min: "approver", everything: true }] },
  { id: "settings", label: "Settings", items: [
    { href: "/connections", label: "Connections", min: "admin" }, { href: "/alerts", label: "Alerts & channels", min: "admin" }, { href: "/noise", label: "Alert noise" }, { href: "/learning", label: "Error detection" }, { href: "/llm", label: "AI provider" },
    { href: "/users", label: "Accounts & teams", min: "admin", local: true }, { href: "/tools", label: "Secret scrubber" }] },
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

function ThemeSwitch() {
  const [theme, choose] = useState<Theme>("system");
  useEffect(() => choose(currentTheme()), []);
  return <div className="ui-lang" role="group" aria-label={t("Colours")}>{THEMES.map(name => <button key={name} type="button" aria-pressed={theme === name} aria-label={t(`theme:${name}`)} title={t(`theme:${name}`)}
    onClick={() => { setTheme(name); choose(name); }}><Icon name={name} /></button>)}</div>;
}

export default function Nav() {
  const [menuOpen, setMenuOpen] = useState(false), [opened, setOpened] = useState<Record<string, boolean>>({});
  const menuToggle = useRef<HTMLButtonElement>(null);
  const s = useMe();
  const path = usePathname();
  const user = s.status === "loading" ? t("Checking session…") : s.status === "error" ? t("Session unverified") : s.me ? s.me.username : t("Signed out");
  const visible = (item: Item) => (!item.min || atLeast(s.me?.role, item.min)) && (!item.local || authMode() === "local")
    && (!item.everywhere || s.me?.everywhere !== false) && (!item.everything || !s.me?.scopes);
  const link = ({ href, label, icon }: Item) => <Link key={href} href={href} prefetch={false} onClick={() => setMenuOpen(false)} aria-current={path === href ? "page" : undefined}>{icon && <Icon name={icon} />}{t(label)}</Link>;
  return <>
    <a className="skip-link" href="#main-content">{t("Skip to main content")}</a>
    <header className="ops-shell-header" onKeyDown={(event) => {
      if (menuOpen && event.key === "Escape") { setMenuOpen(false); menuToggle.current?.focus(); }
    }}>
      <div className="ops-masthead">
        <Link href="/now" className="ops-brand"><svg viewBox="0 0 34 20" aria-hidden="true"><path d="M4 10h26" /><circle cx="4" cy="10" r="3" /><circle cx="12.6" cy="10" r="3" /><circle cx="21.3" cy="10" r="3" /><circle className="now" cx="30" cy="10" r="3" /></svg><span>AIOps</span></Link>
        <button ref={menuToggle} type="button" className="ops-menu-toggle" aria-expanded={menuOpen}
          aria-controls="main-navigation" onClick={() => setMenuOpen(open => !open)}>
          {menuOpen ? t("Close") : t("Menu")}
        </button>
      </div>
      <nav id="main-navigation" className="ops-nav" data-expanded={menuOpen} aria-label={t("Main navigation")}>
        {s.me && <Jump items={[...daily, ...groups.flatMap(g => g.items)].filter(visible)} />}
        <div className="ops-nav-links nav-daily">{daily.filter(visible).map(link)}</div>
        <div className="nav-line">{groups.map(group => {
          const items = group.items.filter(visible), here = items.some(i => i.href === path), open = opened[group.id] ?? here;
          return <div className={`ops-nav-group${here ? " here" : ""}${group.id === "settings" ? " aside" : ""}`} key={group.id}>
            <button type="button" className="ops-nav-caption" aria-expanded={open} aria-controls={`nav-${group.id}`} onClick={() => setOpened(o => ({ ...o, [group.id]: !open }))}>{t(group.label)}</button>
            <div className="ops-nav-links" id={`nav-${group.id}`} hidden={!open}>{items.map(link)}</div>
          </div>;
        })}</div>
        <div className="nav-foot">
          <Link className="ops-identity" href="/" aria-current={path === "/" ? "page" : undefined}>
            <span className="ops-avatar" aria-hidden="true">{s.me?.username?.slice(0, 1).toUpperCase() || "○"}</span>
            <span>{user}<small>{s.me?.role ? t(`role:${s.me.role}`) : t("Account")}</small></span>
          </Link>
          <div className="nav-foot-row"><LanguageSwitch /><ThemeSwitch /></div><Version signedIn={!!s.me} />
        </div>
      </nav>
    </header>
  </>;
}
