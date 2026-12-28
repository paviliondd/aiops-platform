"use client";
import { useState } from "react";
import { postJson } from "../../lib/auth";
import { t } from "../../lib/i18n";
import Gate from "../Gate";
import { ErrorNote, useRun } from "../shared";

const SAMPLE = `2026-10-30T10:00:01Z ERROR connecting to postgresql://appuser:Tr0ub4dor@db.internal:5432/app
Authorization: Bearer abcDEF123456ghiJKL789
DB_PASSWORD=S3cr3tP@ssw0rd!
aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
{"api_key": "abcd1234efgh5678", "region": "ap-southeast-1"}
pod web-5d8f7c9b6d-abcde restarted (OOMKilled), contact ops@example.com`;

function Scrubber() {
  const [text, setText] = useState(SAMPLE), [out, setOut] = useState<{ text: string; findings: Record<string, number> } | null>(null);
  const { busy, error, run } = useRun();
  const found = Object.entries(out?.findings ?? {});
  return <>
    <header className="ops-heading"><div><h1>{t("Secret scrubber")}</h1><p>{t("See what AIOps hides before it stores a log or sends it to an AI provider.")}</p></div></header>
    <section className="ops-panel"><form className="ui-form" onSubmit={e => { e.preventDefault(); void run("scrub", async () => setOut(await postJson("/api/tools/scrub", { text }))); }}>
      <label>{t("Text to check")}<textarea className="mono" rows={8} value={text} onChange={e => setText(e.target.value)} /></label>
      <div className="ui-actions"><button className="ops-button" disabled={!!busy}>{t("Redact secrets")}</button></div></form><ErrorNote text={error} /></section>
    {out && <section className="ops-panel" role="status"><h2>{found.length ? t("{n} secrets hidden", { n: found.reduce((sum, [, n]) => sum + n, 0) }) : t("No secrets detected.")}</h2>
      {found.length > 0 && <p className="ops-subtle">{found.map(([kind, n]) => `${kind}: ${n}`).join(", ")}</p>}<pre className="ops-code log-text">{out.text}</pre></section>}
  </>;
}
export default function Page() { return <main className="ops-workspace"><Gate min="viewer">{() => <Scrubber />}</Gate></main>; }
