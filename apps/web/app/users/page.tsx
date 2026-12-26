"use client";
import { useEffect, useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { t, when } from "../../lib/i18n";
import type { Me } from "../../lib/useMe";
import Gate from "../Gate";
import { ErrorNote } from "../shared";

type User = { username: string; role: string; disabled: boolean; must_change: boolean; locked: boolean; created_at: string };
const ROLES = ["viewer", "operator", "approver", "admin"];

function Users({ me }: { me: Me }) {
  const [users, setUsers] = useState<User[] | null>(null), [error, setError] = useState(""), [message, setMessage] = useState(""), [busy, setBusy] = useState(false);
  const [username, setUsername] = useState(""), [password, setPassword] = useState(""), [role, setRole] = useState("viewer"), [resetting, setResetting] = useState(""), [temporary, setTemporary] = useState("");
  const load = () => getJson<{ items: User[] }>("/api/auth/users").then(r => setUsers(r.items)).catch((e: Error) => setError(e.message));
  useEffect(() => { void load(); }, []);
  async function run(task: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setMessage("");
    try { await task(); setMessage(done); await load(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  }
  const update = (name: string, body: object, done = t("Saved.")) => run(() => postJson(`/api/auth/users/${encodeURIComponent(name)}`, body), done);
  return <>
    <header className="ops-heading"><div><h1>{t("Accounts")}</h1><p>{t("Changes need a requester and a different approver, so create at least two accounts before running any.")}</p></div></header>
    <ErrorNote text={error} />{message && <p role="status" className="ops-callout">{message}</p>}
    <section className="ops-panel"><h2>{t("Add an account")}</h2>
      <form className="ui-filters" onSubmit={e => { e.preventDefault(); void run(async () => { await postJson("/api/auth/users", { username: username.trim().toLowerCase(), password, role }); setUsername(""); setPassword(""); }, t("Account created. They must change the password at first sign-in.")); }}>
        <label>{t("Username")}<input required maxLength={64} autoCapitalize="none" autoComplete="off" value={username} onChange={e => setUsername(e.target.value)} /></label>
        <label>{t("Temporary password")}<input required type="password" minLength={12} autoComplete="new-password" value={password} onChange={e => setPassword(e.target.value)} /></label>
        <label>{t("Role")}<select value={role} onChange={e => setRole(e.target.value)}>{ROLES.map(r => <option key={r} value={r}>{t(`role:${r}`)}</option>)}</select></label>
        <button className="ops-button" disabled={busy}>{t("Create account")}</button>
      </form>
      <p className="ops-subtle">{t(`role-help:${role}`)}</p>
    </section>
    {!users ? !error && <p role="status">{t("Loading…")}</p> : users.map(u => <section className="ops-panel ui-user" key={u.username}>
      <div><strong>{u.username}</strong><small>{[u.disabled && t("Disabled"), u.locked && t("Locked after failed sign-ins"), u.must_change && t("Must change password"), t("Created {time}", { time: when(u.created_at) })].filter(Boolean).join(" · ")}</small></div>
      <label>{t("Role")}<select value={u.role} disabled={busy || u.username === me.username} onChange={e => update(u.username, { role: e.target.value })}>{ROLES.map(r => <option key={r} value={r}>{t(`role:${r}`)}</option>)}</select></label>
      {u.username !== me.username && <div className="ui-actions">
        <button className="ui-button" disabled={busy} onClick={() => { setResetting(resetting === u.username ? "" : u.username); setTemporary(""); }}>{t("Reset password")}</button>
        <button className="ui-button" disabled={busy} onClick={() => update(u.username, { disabled: !u.disabled })}>{u.disabled ? t("Enable") : t("Disable")}</button></div>}
      {resetting === u.username && <form className="ui-filters" onSubmit={e => { e.preventDefault(); void update(u.username, { password: temporary }, t("Password reset. They must change it at next sign-in.")); setResetting(""); }}>
        <label>{t("Temporary password")}<input required type="password" minLength={12} autoComplete="new-password" value={temporary} onChange={e => setTemporary(e.target.value)} /></label><button className="ops-button" disabled={busy}>{t("Save")}</button></form>}
    </section>)}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="admin">{me => <Users me={me} />}</Gate></main>; }
