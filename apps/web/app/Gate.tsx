"use client";

import type { ReactNode } from "react";
import { t } from "../lib/i18n";
import { atLeast, Me, useMe } from "../lib/useMe";
import SignIn, { ChangePasswordForm } from "./SignIn";

/** Shows content once signed in with a sufficient role. The API enforces the same rule; this only guides people. */
export default function Gate({ min, children }: { min: string; children: (me: Me) => ReactNode }) {
  const s = useMe();
  if (s.status === "loading") return <section className="ops-panel" role="status">{t("Loading…")}</section>;
  if (s.status === "error") return <section className="ops-panel ui-error" role="alert">{s.error}</section>;
  if (s.status === "must_change") return <section className="ops-panel ui-signin"><h2>{t("Change password")}</h2><ChangePasswordForm required /></section>;
  if (s.status === "anon" || !s.me) return <SignIn />;
  if (!atLeast(s.me.role, min))
    return <section className="ops-panel">
      {t("This page needs the {need} role. Your role is {have}.", { need: t(`role:${min}`), have: s.me.role ? t(`role:${s.me.role}`) : t("not assigned") })}
      {" "}{t("Ask an administrator for access.")}
    </section>;
  return <>{children(s.me)}</>;
}
