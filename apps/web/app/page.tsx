"use client";
import { useEffect, useState } from "react";
import { authMode, demoMode, logout } from "../lib/auth";
import { t } from "../lib/i18n";
import { useMe } from "../lib/useMe";
import SignIn, { ChangePasswordForm } from "./SignIn";

type Health = { api: boolean; ready: boolean; checks: Record<string, boolean> };

export default function Home() {
  const s = useMe();
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    fetch("/service-health", { cache: "no-store" }).then(r => r.json()).then(setHealth)
      .catch(() => setHealth({ api: false, ready: false, checks: {} }));
  }, []);
  return <main className="ops-workspace connection-page">
    <header className="ops-heading"><h1>{t("Account")}</h1></header>
    <div className="connection-grid">
      <div>
        {s.status === "loading" ? <section className="ops-panel" role="status">{t("Loading…")}</section>
          : s.status === "must_change" ? <section className="ops-panel ui-signin"><h2>{t("Change password")}</h2><ChangePasswordForm required /></section>
          : !s.me ? <>{s.error && <p className="ops-panel ui-error" role="alert">{s.error}</p>}<SignIn /></>
          : <>
            <section className="ops-panel">
              <h2>{s.me.username}</h2>
              <p className="ops-copy">{t("Role")}: {s.me.role ? t(`role:${s.me.role}`) : t("not assigned")}{s.me.email ? ` · ${s.me.email}` : ""}</p>
              {s.me.role && <p className="ops-subtle">{t(`role-help:${s.me.role}`)}</p>}
              <div className="ui-actions"><a className="ops-button" href="/now">{t("Open overview")}</a>
                <button className="ui-button" onClick={() => logout()}>{t("Sign out")}</button></div>
            </section>
            {authMode() === "local" && <details className="ops-panel"><summary>{t("Change password")}</summary><ChangePasswordForm /></details>}
          </>}
        {s.status !== "loading" && demoMode() && <section className="ops-panel"><h2>{t("Try a sample incident")}</h2>
          <p className="ops-copy">{t("Follow a synthetic Kubernetes incident from detection through verification.")}</p>
          <a className="ops-button" href="/demo">{t("Open sample incident")}</a></section>}
      </div>
      <section className="ops-panel connection-health" aria-labelledby="health-title">
        <h2 id="health-title">{t("Service health")}</h2>
        {!health ? <p className="ops-subtle" role="status">{t("Checking…")}</p>
          : !health.api ? <p className="ui-error" role="alert">{t("The API is not answering.")}</p>
          : <><div className="connection-service"><span>API</span><span className={health.ready ? "coverage-ok" : "coverage-missing"}>{health.ready ? t("Ready") : t("Needs attention")}</span></div>
            {Object.entries(health.checks).map(([name, ok]) => <div className="connection-service" key={name}><span>{t(`service:${name}`)}</span><span className={ok ? "coverage-ok" : "coverage-missing"}>{ok ? t("Ready") : t("Needs attention")}</span></div>)}</>}
      </section>
    </div>
  </main>;
}
