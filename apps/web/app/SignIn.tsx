"use client";
import { useEffect, useState, type FormEvent } from "react";
import { authMode, changePassword, getJson, passwordLogin, postJson, startLogin } from "../lib/auth";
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

/** Someone without an account asks for one, or takes the one an invitation offers. */
export function NewAccountForm({ token, onDone }: { token?: string; onDone: (username: string) => void }) {
  const [v, setV] = useState({ username: "", password: "", again: "", display_name: "", note: "" }), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const set = (name: string) => (e: { target: { value: string } }) => setV({ ...v, [name]: e.target.value });
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (v.password !== v.again) return setError(t("The two new passwords do not match."));
    setBusy(true); setError("");
    const username = v.username.trim().toLowerCase(), body = { username, password: v.password, display_name: v.display_name };
    try { await postJson(token ? "/api/auth/join" : "/api/auth/register", token ? { ...body, token } : { ...body, note: v.note }); onDone(username); } catch (e) { setError(message(e)); setBusy(false); }
  }
  return <form className="ui-form" onSubmit={submit}>
    <label>{t("Username")}<input autoComplete="username" autoCapitalize="none" required maxLength={64} value={v.username} onChange={set("username")} /></label>
    <label>{t("Your name")}<span className="optional"> {t("optional")}</span><input autoComplete="name" maxLength={80} value={v.display_name} onChange={set("display_name")} /></label>
    <label>{t("Password")}<input type="password" autoComplete="new-password" required minLength={12} maxLength={200} value={v.password} onChange={set("password")} /><small>{t("At least 12 characters.")}</small></label>
    <label>{t("Repeat the password")}<input type="password" autoComplete="new-password" required minLength={12} maxLength={200} value={v.again} onChange={set("again")} /></label>
    {!token && <label>{t("Your team and what you need")}<span className="optional"> {t("optional")}</span><textarea rows={2} maxLength={300} value={v.note} onChange={set("note")} /></label>}
    {error && <p className="ui-error" role="alert">{error}</p>}
    <button className="ops-button" disabled={busy}>{token ? t("Create my account") : t("Send the request")}</button>
  </form>;
}

export default function SignIn() {
  const [open, setOpen] = useState(false), [asking, setAsking] = useState<"" | "form" | "sent">("");
  useEffect(() => { if (authMode() === "local") getJson<{ registration?: boolean }>("/api/auth/config").then(c => setOpen(!!c.registration)).catch(() => undefined); }, []);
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
  if (asking) return <section className="ops-panel ui-signin" aria-labelledby="signin-title">
    <h2 id="signin-title">{t("Ask for an account")}</h2>
    {asking === "form" ? <><p className="ops-copy">{t("An administrator decides what you may see and do.")}</p><NewAccountForm onDone={() => setAsking("sent")} /></>
      : <p role="status">{t("Request sent. You can sign in as soon as an administrator accepts it.")}</p>}
    <button type="button" className="ui-link" onClick={() => setAsking("")}>{t("Back to sign in")}</button></section>;
  return <section className="ops-panel ui-signin" aria-labelledby="signin-title">
    <h2 id="signin-title">{t("Sign in")}</h2>
    {authMode() === "local" ? <form className="ui-form" onSubmit={submit}>
      <label>{t("Username")}<input autoComplete="username" autoCapitalize="none" required maxLength={64} value={username} onChange={e => setUsername(e.target.value)} /></label>
      <label>{t("Password")}<input type="password" autoComplete="current-password" required maxLength={200} value={password} onChange={e => setPassword(e.target.value)} /></label>
      {error && <p className="ui-error" role="alert">{error}</p>}
      <button className="ops-button" disabled={busy}>{busy ? t("Signing in…") : t("Sign in")}</button>
      {open && <p>{t("No account yet?")} <button type="button" className="ui-link" onClick={() => setAsking("form")}>{t("Ask for one")}</button></p>}
    </form> : <>
      <p className="ops-copy">{t("Use your organization account.")}</p>
      {error && <p className="ui-error" role="alert">{error}</p>}
      <button className="ops-button" onClick={() => { void startLogin().catch(() => setError(t("Unable to start SSO. Check the public endpoint configuration."))); }}>{t("Sign in with SSO")}</button>
    </>}
  </section>;
}
