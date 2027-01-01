"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { t, when } from "../../lib/i18n";
import { RANK, type Me } from "../../lib/useMe";
import { secret } from "../AwsGuide";
import Copy from "../Copy";
import Dialog from "../Dialog";
import Gate from "../Gate";
import { Ago, Empty, ErrorNote, useLoad, useRun } from "../shared";

type User = { username: string; role: string; disabled: boolean; must_change: boolean; locked: boolean; created_at: string; status: "active" | "pending"; display_name: string; note: string; teams: string[] | null; last_login_at: string | null };
type Team = { id: string; name: string; description: string; scopes: Record<string, string[]>; members: string[] };
type Teams = { items: Team[]; clusters: { id: string; display_name: string; namespaces: string[] }[] };
type Invite = { id: string; role: string; teams: string[] | null; note: string; until: string; created_by: string; used_by: string | null; state: string };
type Reach = { role: string; teams: string[] | null };
const ROLES = Object.keys(RANK);

/** The two questions about every person: what may they do, and where. */
function ReachFields({ value, teams, onChange }: { value: Reach; teams: Team[]; onChange: (value: Reach) => void }) {
  const all = value.teams === null || value.role === "admin", chosen = value.teams ?? [];
  return <>
    <fieldset className="choices"><legend>{t("What they may do")}</legend>{ROLES.map(r => <label key={r}><input type="radio" name="role" checked={value.role === r} onChange={() => onChange({ ...value, role: r })} /><span><b>{t(`role:${r}`)}</b><small>{t(`role-help:${r}`)}</small></span></label>)}</fieldset>
    <fieldset className="choices"><legend>{t("Where")}</legend>
      <label><input type="radio" name="where" checked={all} onChange={() => onChange({ ...value, teams: null })} /><span><b>{t("Everywhere")}</b><small>{t("Every cluster and namespace, the audit log and AWS.")}</small></span></label>
      <label><input type="radio" name="where" disabled={value.role === "admin"} checked={!all} onChange={() => onChange({ ...value, teams: chosen })} /><span><b>{t("Only in these teams")}</b><small>{value.role === "admin" ? t("An administrator is never limited.") : t("They see and touch nothing outside the namespaces of their teams.")}</small></span></label>
      {!all && <div className="choice-list">{teams.map(x => <label key={x.id}><input type="checkbox" checked={chosen.includes(x.id)} onChange={e => onChange({ ...value, teams: e.target.checked ? [...chosen, x.id] : chosen.filter(id => id !== x.id) })} />{x.name}</label>)}
        {!teams.length && <p className="ops-subtle">{t("No team yet. Create one first.")}</p>}{teams.length > 0 && !chosen.length && <p className="ui-warn">{t("Without a team this person sees nothing. Choose at least one.")}</p>}</div>}</fieldset></>;
}
const nowhere = (r: Reach) => r.role !== "admin" && r.teams !== null && !r.teams.length;
const cleaned = (r: Reach) => ({ role: r.role, teams: r.role === "admin" ? null : r.teams });

function PersonForm({ user, teams, onSaved }: { user?: User; teams: Team[]; onSaved: (note: string) => void }) {
  const [reach, setReach] = useState<Reach>({ role: user && user.status === "active" ? user.role : "viewer", teams: user && user.status === "active" ? user.teams : [] }), [username, setUsername] = useState(""), [name, setName] = useState(""), [password, setPassword] = useState(() => user ? "" : `${secret(5)}-${secret(5)}-${secret(5)}`), { busy, error, run } = useRun();
  const pending = user?.status === "pending";
  async function save() {
    const ok = await run("save", () => user ? postJson(`/api/auth/users/${encodeURIComponent(user.username)}${pending ? "/accept" : ""}`, cleaned(reach))
      : postJson("/api/auth/users", { username: username.trim().toLowerCase(), password, display_name: name, ...cleaned(reach) }));
    if (ok) onSaved(pending ? t("Accepted. They can sign in now.") : user ? t("Saved. They have to sign in again.") : t("Account created. They must change the password at first sign-in."));
  }
  return <form className="ui-form" onSubmit={e => { e.preventDefault(); void save(); }}>
    {pending && user.note && <blockquote className="ui-quote">{user.note}</blockquote>}
    {!user && <><label>{t("Username")}<input required maxLength={64} autoCapitalize="none" autoComplete="off" value={username} onChange={e => setUsername(e.target.value)} /></label>
      <label>{t("Name")}<span className="optional"> {t("optional")}</span><input maxLength={80} autoComplete="off" value={name} onChange={e => setName(e.target.value)} /></label>
      <label>{t("Temporary password")}<input required minLength={12} autoComplete="off" spellCheck={false} value={password} onChange={e => setPassword(e.target.value)} /><small>{t("Give it to them in person or by phone. They choose their own at the first sign-in.")}</small></label></>}
    <ReachFields value={reach} teams={teams} onChange={setReach} /><ErrorNote text={error} />
    <div className="ui-actions"><button className="ops-button" disabled={!!busy || ((!user || pending) && nowhere(reach))}>{pending ? t("Accept") : user ? t("Save") : t("Create account")}</button></div></form>;
}

function InviteForm({ teams, onMade }: { teams: Team[]; onMade: () => void }) {
  const [reach, setReach] = useState<Reach>({ role: "viewer", teams: [] }), [note, setNote] = useState(""), [link, setLink] = useState(""), { busy, error, run } = useRun();
  if (link) return <><p>{t("Send this link to one person. It works once, and nobody can show it again.")}</p><Copy title={t("Invitation")} text={link} /></>;
  return <form className="ui-form" onSubmit={async e => { e.preventDefault(); await run("make", async () => { const r = await postJson<{ path: string }>("/api/auth/invites", { ...cleaned(reach), note, hours: 72 }); setLink(window.location.origin + r.path); onMade(); }); }}>
    <label>{t("For whom")}<input required maxLength={100} value={note} onChange={e => setNote(e.target.value)} /><small>{t("Only a note for you. The person chooses a username and a password.")}</small></label>
    <ReachFields value={reach} teams={teams} onChange={setReach} /><ErrorNote text={error} /><div className="ui-actions"><button className="ops-button" disabled={!!busy || nowhere(reach)}>{t("Create the link")}</button></div></form>;
}

const slug = (name: string) => name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
function TeamForm({ team, data, onSaved }: { team?: Team; data: Teams; onSaved: () => void }) {
  const [name, setName] = useState(team?.name ?? ""), [scopes, setScopes] = useState<Record<string, string[]>>(team?.scopes ?? {}), { busy, error, run } = useRun();
  const set = (cluster: string, names: string[]) => { const { [cluster]: _, ...rest } = scopes; setScopes(names.length ? { ...rest, [cluster]: names } : rest); };
  return <form className="ui-form" onSubmit={async e => { e.preventDefault(); if (await run("save", () => postJson("/api/auth/teams", { id: team?.id ?? slug(name), name, scopes }))) onSaved(); }}>
    <label>{t("Name of the team")}<input required maxLength={60} value={name} onChange={e => setName(e.target.value)} /></label>
    {data.clusters.map(c => { const mine = scopes[c.id] ?? [], all = mine.includes("*"), names = [...new Set([...c.namespaces, ...mine.filter(n => n !== "*")])].sort();
      return <fieldset className="choices" key={c.id}><legend>{c.display_name}</legend><label><input type="checkbox" checked={all} onChange={e => set(c.id, e.target.checked ? ["*"] : [])} /><span><b>{t("The whole cluster")}</b><small>{t("Also namespaces that are created later, and problems of nodes.")}</small></span></label>
        {!all && <div className="choice-list">{names.map(n => <label key={n}><input type="checkbox" checked={mine.includes(n)} onChange={e => set(c.id, e.target.checked ? [...mine, n] : mine.filter(x => x !== n))} />{n}</label>)}</div>}</fieldset>; })}
    <ErrorNote text={error} /><div className="ui-actions"><button className="ops-button" disabled={!!busy || !Object.keys(scopes).length}>{t("Save")}</button></div></form>;
}

type Open = { what: "new" } | { what: "invite" } | { what: "person"; user: User } | { what: "team"; team?: Team };
function People({ me }: { me: Me }) {
  const { data: users, error, reload } = useLoad<{ items: User[] }>("/api/auth/users", 30), { data: teams, reload: reloadTeams } = useLoad<Teams>("/api/auth/teams", 60), { data: invites, reload: reloadInvites } = useLoad<{ items: Invite[] }>("/api/auth/invites", 60), { data: config, reload: reloadConfig } = useLoad<{ registration: boolean }>("/api/auth/config", 300);
  const [open, setOpen] = useState<Open | null>(null), [note, setNote] = useState(""), { busy, error: failed, run } = useRun();
  if (!users || !teams) return error ? <ErrorNote text={error} /> : <p role="status">{t("Loading…")}</p>;
  const all = async () => { await Promise.all([reload(), reloadTeams(), reloadInvites()]); };
  const act = (name: string, path: string, body: object, done: string) => run(name, async () => { setNote(""); await postJson(path, body); await all(); setNote(done); });
  const person = (u: User) => `/api/auth/users/${encodeURIComponent(u.username)}`, saved = (text: string) => { setOpen(null); setNote(text); void all(); };
  const waiting = users.items.filter(u => u.status === "pending"), active = users.items.filter(u => u.status === "active"), openInvites = invites?.items.filter(i => i.state === "open") ?? [];
  const where = (list: string[] | null, role: string) => list === null || role === "admin" ? t("Everywhere") : list.length ? list.map(id => teams.items.find(x => x.id === id)?.name ?? id).join(", ") : t("Nothing yet");
  const places = (x: Team) => Object.entries(x.scopes).map(([c, names]) => { const cluster = teams.clusters.find(k => k.id === c)?.display_name ?? c; return names.includes("*") ? t("all of {cluster}", { cluster }) : teams.clusters.length > 1 ? `${names.join(", ")} (${cluster})` : names.join(", "); }).join("; ");
  return <>
    <header className="ops-heading with-actions"><div><h1>{t("Accounts & teams")}</h1><p>{t("The role says what someone may do, the teams say where. A change needs a requester and a different approver, so create at least two accounts.")}</p></div>
      <div className="ui-actions"><button className="ops-button" onClick={() => setOpen({ what: "invite" })}>{t("Invite someone")}</button><button className="ui-button" onClick={() => setOpen({ what: "new" })}>{t("Add an account")}</button></div></header>
    <ErrorNote text={error || failed} />{note && <p role="status" className="ops-callout">{note}</p>}
    {waiting.length > 0 && <section className="ops-panel waiting" aria-labelledby="waiting"><h2 id="waiting">{t("Waiting for you")} <span className="count">{waiting.length}</span></h2>
      {waiting.map(u => <div className="ui-line" key={u.username}><div><strong>{u.display_name || u.username}</strong> <small>{u.username}, <Ago at={u.created_at} /></small>{u.note && <p>{u.note}</p>}</div>
        <div className="ui-actions"><button className="ops-button" onClick={() => setOpen({ what: "person", user: u })}>{t("Look and accept")}</button><button className="ui-button" disabled={!!busy} onClick={() => act("reject", `${person(u)}/reject`, {}, t("The request was removed."))}>{t("Reject")}</button></div></div>)}</section>}
    <section aria-labelledby="people"><h2 id="people">{t("People")}</h2><div className="ui-table people"><table><thead><tr><th>{t("Name")}</th><th>{t("Role")}</th><th>{t("Where")}</th><th>{t("Last sign-in")}</th><th><span className="ui-hidden">{t("Actions")}</span></th></tr></thead>
      <tbody>{active.map(u => <tr key={u.username} className={u.disabled ? "ui-off" : undefined}><th scope="row"><div className="person"><span className="ops-avatar" aria-hidden="true">{(u.display_name || u.username).slice(0, 1).toUpperCase()}</span><span>{u.display_name || u.username}{u.display_name && <small>{u.username}</small>}
          {(u.disabled || u.locked || u.must_change) && <small className="ui-warn">{[u.disabled && t("Disabled"), u.locked && t("Locked after failed sign-ins"), u.must_change && t("Must change password")].filter(Boolean).join(", ")}</small>}</span></div></th>
        <td data-label={t("Role")}>{t(`role:${u.role}`)}</td><td data-label={t("Where")}>{where(u.teams, u.role)}</td><td data-label={t("Last sign-in")} title={t("Created {time}", { time: when(u.created_at) })}>{u.last_login_at ? <Ago at={u.last_login_at} /> : t("never")}</td>
        <td>{u.username === me.username ? <small>{t("You")}</small> : <div className="ui-actions"><button className="ui-button" onClick={() => setOpen({ what: "person", user: u })}>{t("Change")}</button>
          <details className="menu"><summary className="ui-button">{t("Other actions")}</summary><div>
            <button disabled={!!busy} onClick={() => { const password = `${secret(5)}-${secret(5)}-${secret(5)}`; void act("reset", person(u), { password }, t("New temporary password for {name}: {password}", { name: u.username, password })); }}>{t("Reset password")}</button>
            <button disabled={!!busy} onClick={() => act("out", person(u), {}, t("{name} was signed out everywhere.", { name: u.username }))}>{t("Sign out everywhere")}</button>
            <button disabled={!!busy} onClick={() => act("off", person(u), { disabled: !u.disabled }, t("Saved."))}>{u.disabled ? t("Enable") : t("Disable")}</button></div></details></div>}</td></tr>)}</tbody></table></div></section>
    <div className="now-columns spaced"><section aria-labelledby="teams"><div className="section-head"><h2 id="teams">{t("Teams")}</h2><button className="ui-button" onClick={() => setOpen({ what: "team" })}>{t("New team")}</button></div>
      {teams.items.map(x => <div className="ui-line" key={x.id}><div><strong>{x.name}</strong> <small>{t("Members: {n}", { n: x.members.length })}</small><p className="ops-subtle">{places(x)}</p></div><div className="ui-actions"><button className="ui-button" onClick={() => setOpen({ what: "team", team: x })}>{t("Edit")}</button>
        <button className="ui-button" disabled={!!busy || x.members.length > 0} title={x.members.length ? t("People are still in this team.") : undefined} onClick={() => act("team", `/api/auth/teams/${x.id}/delete`, {}, t("Team removed."))}>{t("Remove")}</button></div></div>)}
      {!teams.items.length && <Empty title={t("No teams yet.")}>{t("A team is a name for some namespaces, for example everything that belongs to the shop.")}</Empty>}</section>
      <section aria-labelledby="joining"><h2 id="joining">{t("New people")}</h2>
        <label className="switch"><input type="checkbox" role="switch" checked={!!config?.registration} disabled={!!busy || !config} onChange={e => run("open", async () => { await postJson("/api/auth/registration", { enabled: e.target.checked }); await reloadConfig(); })} /><span><b>{t("Let people ask for an account")}</b><small>{t("The sign-in page gets a link. Nobody gets in before you accept them.")}</small></span></label>
        {openInvites.map(i => <div className="ui-line" key={i.id}><div><strong>{i.note || t("Invitation")}</strong><p className="ops-subtle">{t(`role:${i.role}`)}, {where(i.teams, i.role)}. {t("Valid until {time}", { time: when(i.until) })}</p></div><button className="ui-button" disabled={!!busy} onClick={() => act("revoke", `/api/auth/invites/${i.id}/delete`, {}, t("The invitation no longer works."))}>{t("Withdraw")}</button></div>)}</section></div>
    {open && <Dialog title={open.what === "new" ? t("Add an account") : open.what === "invite" ? t("Invite someone") : open.what === "team" ? open.team?.name ?? t("New team") : open.user.display_name || open.user.username} onClose={() => setOpen(null)}>
      {open.what === "invite" ? <InviteForm teams={teams.items} onMade={() => void reloadInvites()} /> : open.what === "team" ? <TeamForm team={open.team} data={teams} onSaved={() => saved(t("Saved."))} /> : <PersonForm user={open.what === "person" ? open.user : undefined} teams={teams.items} onSaved={saved} />}</Dialog>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="admin">{me => <People me={me} />}</Gate></main>; }
