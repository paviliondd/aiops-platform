"use client";

import { useEffect, useRef, useState } from "react";
import { handleCallback, takeReturnPath } from "../../lib/auth";
import { t } from "../../lib/i18n";

export default function Callback() {
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    handleCallback()
      .then(() => window.location.replace(takeReturnPath()))
      .catch((e: Error) => setError(e.message));
  }, []);
  return <main className="ops-workspace">
    {error ? <section className="ops-panel">
      <h2>{t("Sign-in failed")}</h2>
      <p className="ui-error" role="alert">{error}</p>
      <a className="ops-button" href="/">{t("Try again")}</a>
    </section> : <p role="status">{t("Completing sign-in…")}</p>}
  </main>;
}
