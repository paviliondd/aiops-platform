"use client";

import { t } from "../../lib/i18n";
import { useCallback, useEffect, useState } from "react";
import { apiFetch, errorText } from "../../lib/auth";
import { atLeast, Me } from "../../lib/useMe";
import { badge, btnPrimary, card, fmtTime, h2, input, mono, muted, td, th } from "../../lib/ui";
import Gate from "../Gate";

type Status = {
  configured: boolean; config_error: string | null; cost_tracking: boolean;
  providers: { provider: string; model: string; has_key: boolean; input_usd_per_mtok: number; output_usd_per_mtok: number }[];
  daily_budget_usd: number; spent_today_usd: number; remaining_usd: number; max_input_chars: number; max_output_tokens: number;
};
type Usage = {
  at: string; actor: string; purpose: string; provider: string; model: string; status: string;
  input_tokens: number; output_tokens: number; cost_usd: number; error: string | null;
};
type Result = {
  text: string; provider: string; model: string; input_tokens: number; output_tokens: number;
  cost_usd: number; fallback_used: boolean; redactions: Record<string, number>;
};

function LlmView({ me }: { me: Me }) {
  const [st, setSt] = useState<Status | null>(null);
  const [usage, setUsage] = useState<Usage[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("What does CrashLoopBackOff mean in Kubernetes?");
  const [system, setSystem] = useState("");
  const [res, setRes] = useState<Result | null>(null);
  const [callErr, setCallErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await apiFetch("/api/llm/status");
    if (r.status === 200) setSt(r.body as Status);
    else setErr(errorText(r.status, r.body));
    if (atLeast(me.role, "approver")) {
      const u = await apiFetch("/api/llm/usage?limit=20");
      if (u.status === 200) setUsage((u.body as { items: Usage[] }).items);
    }
  }, [me.role]);

  useEffect(() => {
    load().catch(() => setErr(t("Could not reach the API")));
  }, [load]);

  async function run() {
    setBusy(true); setRes(null); setCallErr(null);
    const r = await apiFetch("/api/llm/complete", "POST", { prompt, system, purpose: "playground" });
    setBusy(false);
    if (r.status === 200) setRes(r.body as Result);
    else setCallErr(errorText(r.status, r.body));
    load().catch(() => {});
  }

  return (
    <>
      <section style={card}>
        <h2 style={h2}>{t("Gateway status")}</h2>
        {err && <p style={{ color: "var(--bad)" }}>{err}</p>}
        {st && (
          <>
            <p>
              <span style={badge(st.configured ? "green" : "yellow")}>{st.configured ? t("CONFIGURED") : t("NOT CONFIGURED")}</span>{" "}
              {st.config_error && <span style={{ color: "var(--bad)" }}>{st.config_error}</span>}
            </p>
            {!st.configured && (
              <p style={muted}>
                {t("Run")} <code>./install.sh ai</code> {t("on the machine that installed AIOps, or set LLM_PROVIDERS and the API key on the server. Without AI, the built-in rules still diagnose incidents.")}
              </p>
            )}
            <p>
              {t("Daily budget:")}{" "}<b>${st.daily_budget_usd}</b>{" "}{t("· used")}{" "}<b>${st.spent_today_usd}</b>{" "}{t("· remaining")}{" "}<b>${st.remaining_usd}</b>
              {!st.cost_tracking && st.configured && (
                <span style={{ ...badge("yellow"), marginLeft: 8 }}>{t("Pricing is missing. Reported costs may be incomplete.")}</span>
              )}
            </p>
            <ol style={{ paddingLeft: 20 }}>
              {st.providers.map((p, i) => (
                <li key={i}>
                  {p.provider} · <span style={mono}>{p.model}</span>{" "}
                  <span style={badge(p.has_key ? "green" : "red")}>{p.has_key ? t("API key configured") : t("API key missing")}</span>
                  {i > 0 && <span style={muted}>{" "}{t("(fallback)")}</span>}
                </li>
              ))}
            </ol>
          </>
        )}
      </section>

      {atLeast(me.role, "operator") && (
        <section style={card}>
          <h2 style={h2}>{t("Test the AI gateway")}</h2>
          <p style={{ ...muted, marginTop: 0 }}>{t("Prompts are screened for secrets and personal data. Audit records contain request metadata.")}</p>
          <input style={{ ...input, marginBottom: 8 }} placeholder={t("System prompt (optional)")} value={system} onChange={(e) => setSystem(e.target.value)} />
          <textarea style={{ ...input, minHeight: 110 }} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          <button style={{ ...btnPrimary, marginTop: 10 }} onClick={run} disabled={busy || !prompt.trim()}>
            {busy ? t("Sending…") : t("Send")}
          </button>
          {callErr && <p style={{ color: "var(--bad)" }}>{callErr}</p>}
          {res && (
            <div style={{ marginTop: 10 }}>
              <pre style={{ ...mono, whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{res.text}</pre>
              <p style={muted}>
                {res.provider}/{res.model} · {res.input_tokens} {t("in")} / {res.output_tokens} {t("out")} · ${res.cost_usd}
                {res.fallback_used && ` · ${t("used fallback provider")}`}
                {Object.keys(res.redactions).length > 0 && ` · redacted: ${JSON.stringify(res.redactions)}`}
              </p>
            </div>
          )}
        </section>
      )}

      {atLeast(me.role, "approver") && (
        <section style={card}>
          <h2 style={h2}>{t("Recent usage")}</h2>
          {usage.length === 0 ? <p style={muted}>{t("No requests yet.")}</p> : (
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr>{["Time", "User", "Provider / model", "Status", "Input / output tokens", "USD"].map((h) => <th key={h} style={th}>{t(h)}</th>)}</tr></thead>
                <tbody>
                  {usage.map((u, i) => (
                    <tr key={i}>
                      <td style={td}>{fmtTime(u.at)}</td><td style={td}>{u.actor}</td>
                      <td style={{ ...td, ...mono }}>{u.provider}/{u.model}</td>
                      <td style={td}><span style={badge(u.status === "ok" ? "green" : "red")}>{u.status}</span> {u.error}</td>
                      <td style={td}>{u.input_tokens}/{u.output_tokens}</td><td style={td}>{u.cost_usd}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </>
  );
}

export default function Page() {
  return (
    <main className="ops-workspace">
      <h1 style={{ marginBottom: 4 }}>{t("AI provider and budget")}</h1>
      <p style={{ ...muted, marginTop: 0 }}>{t("Manage model access, fallback providers, budgets, and secret redaction.")}</p>
      <Gate min="viewer">{(me) => <LlmView me={me} />}</Gate>
    </main>
  );
}
