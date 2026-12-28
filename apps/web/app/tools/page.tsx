"use client";

import { t } from "../../lib/i18n";
import { useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { btnPrimary, card, h2, input, mono, muted, td, th } from "../../lib/ui";
import Gate from "../Gate";

const SAMPLE = `2026-10-30T10:00:01Z ERROR connecting to postgresql://appuser:Tr0ub4dor@db.internal:5432/app
Authorization: Bearer abcDEF123456ghiJKL789
DB_PASSWORD=S3cr3tP@ssw0rd!
aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
{"api_key": "abcd1234efgh5678", "region": "ap-southeast-1"}
pod web-5d8f7c9b6d-abcde restarted (OOMKilled), contact ops@example.com`;

function Scrubber() {
  const [text, setText] = useState(SAMPLE);
  const [out, setOut] = useState<{ text: string; findings: Record<string, number> } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    const r = await apiFetch("/api/tools/scrub", "POST", { text });
    if (r.status === 200) {
      setOut(r.body as { text: string; findings: Record<string, number> });
      setErr(null);
    } else setErr(errorText(r.status, r.body));
  }

  return (
    <>
      <section style={card}>
        <h2 style={h2}>{t("Input (logs, manifests, chat messages)")}</h2>
        <textarea style={{ ...input, ...mono, minHeight: 180 }} value={text} onChange={(e) => setText(e.target.value)} />
        <button style={{ ...btnPrimary, marginTop: 10 }} onClick={run}>{t("Redact secrets")}</button>
        {err && <p style={{ color: "var(--bad)" }}>{err}</p>}
      </section>
      {out && (
        <section style={card}>
          <h2 style={h2}>{t("Results")}</h2>
          <pre style={{ ...mono, whiteSpace: "pre-wrap", wordBreak: "break-word", margin: 0 }}>{out.text}</pre>
          <h2 style={{ ...h2, marginTop: 16 }}>{t("Detected")}</h2>
          {Object.keys(out.findings).length === 0 ? (
            <p style={muted}>{t("No secrets detected.")}</p>
          ) : (
            <table style={{ borderCollapse: "collapse", fontSize: 13 }}>
              <thead><tr><th style={th}>{t("Type")}</th><th style={th}>{t("Count")}</th></tr></thead>
              <tbody>
                {Object.entries(out.findings).map(([k, v]) => (
                  <tr key={k}><td style={td}>{k}</td><td style={td}>{v}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </>
  );
}

export default function Page() {
  return (
    <main className="ops-workspace">
      <h1 style={{ marginBottom: 4 }}>{t("Secret scrubber")}</h1>
      <p style={{ ...muted, marginTop: 0 }}>
        {t("Test redaction for passwords, tokens, API keys, connection strings, and email addresses.")}
      </p>
      <Gate min="viewer">{() => <Scrubber />}</Gate>
    </main>
  );
}
