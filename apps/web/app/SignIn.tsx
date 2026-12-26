"use client";
import { useState, type FormEvent } from "react";
import { authMode, changePassword, passwordLogin, startLogin } from "../lib/auth";
import { t } from "../lib/i18n";

function message(error: unknown): string {
  return error instanceof Error && !(error instanceof TypeError) ? error.message : t("Could not reach the API.");
}

export function ChangePasswordForm({ required = false }: { required?: boolean }) {
  const [current, setCurrent] = useState(""), [next, setNext] = useState(""), [again, setAgain] = useState("");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false), [done, setDone] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (next !== again) return setError(t("The two new passwords do not match."));
    setBusy(true); setError("");
    try {
      await changePassword(current, next);
      if (required) return window.location.reload();
      setDone(true); setCurrent(""); setNext(""); setAgain("");
    } catch (e) { setError(message(e)); }
    setBusy(false);
  }
  return <form className="ui-form" onSubmit={submit}>
    {required && <p>{t("An administrator set this password. Choose your own before continuing.")}</p>}
    <label>{t("Current password")}<input type="password" autoComplete="current-password" required value={current} onChange={e => setCurrent(e.target.value)} /></label>
    <label>{t("New password")}<input type="password" autoComplete="new-password" required minLength={12} value={next} onChange={e => setNext(e.target.value)} /><small>{t("At least 12 characters.")}</small></label>
    <label>{t("Repeat the new password")}<input type="password" autoComplete="new-password" required minLength={12} value={again} onChange={e => setAgain(e.target.value)} /></label>
    {error && <p className="ui-error" role="alert">{error}</p>}
    {done && <p role="status">{t("Password changed.")}</p>}
    <button className="ops-button" disabled={busy}>{t("Change password")}</button>
  </form>;
}

export default function SignIn() {
  const [username, setUsername] = useState(""), [password, setPassword] = useState("");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      await passwordLogin(username.trim().toLowerCase(), password);
      if (window.location.pathname === "/") window.location.replace("/now");
      else window.location.reload();
    } catch (e) { setError(message(e)); setBusy(false); }
  }
  return <section className="ops-panel ui-signin" aria-labelledby="signin-title">
    <h2 id="signin-title">{t("Sign in")}</h2>
    {authMode() === "local" ? <form className="ui-form" onSubmit={submit}>
      <label>{t("Username")}<input autoComplete="username" autoCapitalize="none" required maxLength={64} value={username} onChange={e => setUsername(e.target.value)} /></label>
      <label>{t("Password")}<input type="password" autoComplete="current-password" required maxLength={200} value={password} onChange={e => setPassword(e.target.value)} /></label>
      {error && <p className="ui-error" role="alert">{error}</p>}
      <button className="ops-button" disabled={busy}>{busy ? t("Signing in…") : t("Sign in")}</button>
    </form> : <>
      <p className="ops-copy">{t("Use your organization account.")}</p>
      {error && <p className="ui-error" role="alert">{error}</p>}
      <button className="ops-button" onClick={() => { void startLogin().catch(() => setError(t("Unable to start SSO. Check the public endpoint configuration."))); }}>{t("Sign in with SSO")}</button>
    </>}
  </section>;
}
