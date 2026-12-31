"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { t, when } from "../../lib/i18n";
import { atLeast, Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Empty, ErrorNote, useLoad, useRun } from "../shared";

type Status = {
  configured: boolean; config_error: string | null; refusal?: string | null; cost_tracking: boolean;
  providers: { provider: string; model: string; has_key: boolean; input_usd_per_mtok: number; output_usd_per_mtok: number }[];
  daily_budget_usd: number; spent_today_usd: number; remaining_usd: number;
};
type Usage = { at: string; actor: string; purpose: string; provider: string; model: string; status: string; input_tokens: number; output_tokens: number; cost_usd: number; error: string | null };
type Result = { text: string; provider: string; model: string; input_tokens: number; output_tokens: number; cost_usd: number; fallback_used: boolean; redactions: Record<string, number> };

function Ai({ me }: { me: Me }) {
  const { data: status, error, reload } = useLoad<Status>("/api/llm/status", 60);
  const { data: usage, reload: reloadUsage } = useLoad<{ items: Usage[] }>(atLeast(me.role, "approver") ? "/api/llm/usage?limit=20" : "", 60);
  const [prompt, setPrompt] = useState(() => t("What does CrashLoopBackOff mean in Kubernetes?")), [system, setSystem] = useState(""), [result, setResult] = useState<Result | null>(null);
  const { busy, error: sendError, run } = useRun();
  const used = status && status.daily_budget_usd > 0 ? Math.min(100, status.spent_today_usd / status.daily_budget_usd * 100) : 0;
  const hidden = Object.values(result?.redactions ?? {}).reduce((sum, n) => sum + n, 0);
  return <>
    <header className="ops-heading"><div><h1>{t("AI provider and budget")}</h1><p>{t("Which model explains incidents, and what it may cost per day.")}</p></div></header>
    <ErrorNote text={error} />
    {status && <section className="ops-panel">
      <h2>{status.configured ? t("AI is on") : t("AI is off")}</h2>
      {status.config_error && <ErrorNote text={status.config_error} />}
      {status.refusal && <ErrorNote text={t(`error:${status.refusal}`)} />}
      {!status.configured ? <p className="ops-copy">{t("Built-in rules still diagnose incidents.")} {atLeast(me.role, "admin") ? <a href="/connections">{t("Connect an AI provider")}</a> : t("An administrator can connect an AI provider.")}</p>
        : <ul className="ui-findings">{status.providers.map((p, i) => <li key={i}><span className={p.has_key ? "coverage-ok" : "coverage-missing"}>{p.has_key ? t("Key present") : t("Key missing")}</span>
          <div><b>{p.model}</b><p>{i === 0 ? t("{name}, asked first", { name: p.provider }) : t("{name}, asked when the ones above fail", { name: p.provider })}</p></div></li>)}</ul>}
      <div className="ui-budget-day"><p>{t("Spent today: ${spent} of ${total}", { spent: status.spent_today_usd, total: status.daily_budget_usd })}</p>
        <div className="ui-budget" role="img" aria-label={t("{n}% of the daily budget", { n: Math.round(used) })}><b className={used >= 100 ? "over" : ""} style={{ width: `${used}%` }} /></div></div>
      {!status.cost_tracking && status.configured && <p className="ops-subtle">{t("Pricing is missing. Reported costs may be incomplete.")}</p>}
    </section>}
    {status?.configured && atLeast(me.role, "operator") && <section className="ops-panel"><h2>{t("Try it")}</h2>
      <form className="ui-form" onSubmit={e => { e.preventDefault(); setResult(null); void run("send", async () => setResult(await postJson<Result>("/api/llm/complete", { prompt, system, purpose: "playground" }))).then(() => { void reload(); void reloadUsage(); }); }}>
        <label>{t("Question")}<textarea rows={3} required value={prompt} onChange={e => setPrompt(e.target.value)} /></label>
        <label>{t("Instructions for the model (optional)")}<input value={system} onChange={e => setSystem(e.target.value)} /></label>
        <p className="ops-subtle">{t("Secrets and personal data are removed before anything is sent.")}</p>
        <div className="ui-actions"><button className="ops-button" disabled={!!busy || !prompt.trim()}>{busy ? t("Sending…") : t("Send")}</button></div>
      </form>
      <ErrorNote text={sendError} />
      {result && <div className="ops-callout"><p className="log-text">{result.text}</p><small>{t("{model}, {input} tokens in, {output} tokens out, ${cost}", { model: result.model, input: result.input_tokens, output: result.output_tokens, cost: result.cost_usd })}{result.fallback_used && `. ${t("The backup provider answered")}`}{hidden > 0 && `. ${t("{n} secrets were hidden", { n: hidden })}`}</small></div>}
    </section>}
    {usage && <section className="ops-panel"><h2>{t("Recent usage")}</h2>
      {!usage.items.length ? <Empty title={t("No requests yet.")} /> : <div className="ui-scroll"><table className="ops-table"><thead><tr>{["Time", "User", "Model", "Status", "Input / output tokens", "USD"].map(h => <th key={h}>{t(h)}</th>)}</tr></thead>
        <tbody>{usage.items.map((u, i) => <tr key={i}><td>{when(u.at)}</td><td>{u.actor}</td><td>{u.model}</td><td><span className={u.status === "ok" ? "coverage-ok" : "coverage-missing"}>{u.status === "ok" ? t("Answered") : t("Failed")}</span>{u.error && <small> {u.error.startsWith("provider_") ? t(`reason:${u.error}`) : u.error}</small>}</td><td>{u.input_tokens} / {u.output_tokens}</td><td>{u.cost_usd}</td></tr>)}</tbody></table></div>}
    </section>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{me => <Ai me={me} />}</Gate></main>; }
