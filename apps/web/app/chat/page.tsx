"use client";
import { useEffect, useRef, useState } from "react";
import { getJson, postJson } from "../../lib/auth";
import { getLang, t } from "../../lib/i18n";
import { atLeast, type Me } from "../../lib/useMe";
import Gate from "../Gate";
import { Ago, ErrorNote, useLoad, useRun } from "../shared";

type Step = { number: number; tool: string; args: Record<string, string>; error: string | null; result: string };
type Message = { role: "user" | "assistant"; text: string; at: string; steps?: Step[]; sources?: number[]; unsure?: boolean; model?: string; cost_usd?: number };
type Thread = { id: string; title: string; messages: Message[] };
type List = { items: { id: string; title: string; updated_at: string }[]; available: boolean; configured: boolean };
const EXAMPLES = ["What needs attention right now?", "What changed before the latest incident?", "Which services have the most errors today?", "Who is on call, and what is still open?"];

function pretty(text: string) { try { return JSON.stringify(JSON.parse(text), null, 2); } catch { return text; } }

function Answer({ m }: { m: Message }) {
  return <article className="ui-message"><p className="incident-rca-text">{m.text}</p>
    {m.unsure && <p className="ops-callout">{t("The data does not fully support this answer. Check it yourself.")}</p>}
    {!!m.steps?.length && <details><summary>{t("Data used: {list}", { list: m.steps.map(s => `${m.sources?.includes(s.number) ? "✓ " : ""}${t(`tool:${s.tool}`)}`).join(", ") })}</summary>
      {m.steps.map(s => <details key={s.number}><summary>[{s.number}] {t(`tool:${s.tool}`)} <small>{Object.entries(s.args).map(([k, v]) => `${k}=${v}`).join(" ")}</small></summary><pre className="ops-code">{pretty(s.result)}</pre></details>)}</details>}
    <small>{m.model}{m.cost_usd !== undefined && ` · $${m.cost_usd.toFixed(4)}`}</small></article>;
}

function Chat({ me }: { me: Me }) {
  const { data: list, error, reload } = useLoad<List>("/api/chat/threads", 300), { busy, error: failed, run } = useRun();
  const [thread, setThread] = useState<Thread | null>(null), [text, setText] = useState(""), [asked, setAsked] = useState(""), end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [thread, asked]);
  const ask = async (question: string) => {
    setAsked(question); setText("");
    const done = await run("ask", async () => { setThread(await postJson<Thread>("/api/chat", { question, language: getLang(), ...(thread ? { thread_id: thread.id } : {}) })); await reload(); });
    setAsked("");
    if (!done) setText(question);
  };
  return <>
    <header className="ops-heading"><div><h1>{t("Ask AIOps")}</h1><p>{t("Answers come from your incidents, logs and changes. It can only read; it never changes anything.")}</p></div></header>
    <ErrorNote text={error} />
    {list && !list.configured && <p className="ops-callout">{t("Connect an AI provider first.")} {atLeast(me.role, "admin") && <a href="/llm">{t("Set up AI")}</a>}</p>}
    <div className="ui-chat"><aside className="ops-panel"><button className="ui-button" disabled={!!busy} onClick={() => { setThread(null); setText(""); }}>{t("New question")}</button>
      {list?.items.map(i => <button key={i.id} className="ui-row" aria-pressed={thread?.id === i.id} disabled={!!busy} onClick={() => run("open", async () => setThread(await getJson<Thread>(`/api/chat/threads/${i.id}`)))}><strong>{i.title}</strong><small><Ago at={i.updated_at} /></small></button>)}</aside>
      <section className="ops-panel">
        {!thread && !asked && <div className="ui-examples">{EXAMPLES.map(e => <button key={e} className="ui-button" disabled={!!busy || !list?.available} onClick={() => ask(t(e))}>{t(e)}</button>)}</div>}
        <div aria-live="polite">{thread?.messages.map((m, i) => m.role === "user" ? <p key={i} className="ui-question">{m.text}</p> : <Answer key={i} m={m} />)}
          {asked && <><p className="ui-question">{asked}</p><p role="status" className="ops-subtle">{t("Reading the data. This can take up to a minute.")}</p></>}</div><div ref={end} />
        <ErrorNote text={failed} />
        <form className="ui-ask" onSubmit={e => { e.preventDefault(); void ask(text.trim()); }}>
          <label><span className="ui-hidden">{t("Your question")}</span><textarea rows={2} required minLength={3} maxLength={1000} value={text} placeholder={t("Ask about incidents, logs, changes, SLOs…")} onChange={e => setText(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} /></label>
          <button className="ops-button" disabled={!!busy || text.trim().length < 3 || !list?.available}>{t("Ask")}</button></form>
        {thread && <button className="ui-link" disabled={!!busy} onClick={() => run("delete", async () => { await postJson(`/api/chat/threads/${thread.id}/delete`, {}); setThread(null); await reload(); })}>{t("Delete this conversation")}</button>}
      </section></div>
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="operator">{me => <Chat me={me} />}</Gate></main>; }
