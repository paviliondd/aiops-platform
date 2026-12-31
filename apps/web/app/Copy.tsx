"use client";
import { useState } from "react";
import { t } from "../lib/i18n";
import { Icon } from "./icons";

/** Text to paste somewhere else, with a button that copies it. */
export default function Copy({ text, title, children }: { text: string; title: string; children?: React.ReactNode }) {
  const [state, setState] = useState("");
  async function copy() {
    try { await navigator.clipboard.writeText(text); setState(t("Copied")); } catch { setState(t("Select the text and copy it yourself.")); }
    setTimeout(() => setState(""), 3000);
  }
  return <figure className="copy"><figcaption><b>{title}</b><button type="button" className="ui-button" onClick={() => void copy()}><Icon name="copy" />{state || t("Copy")}</button></figcaption>{children}<pre className="ops-code" tabIndex={0}>{text}</pre></figure>;
}
