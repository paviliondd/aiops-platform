"use client";
import type { ReactNode } from "react";
import { setLang, type Lang } from "../lib/i18n";

/** Sets the language before anything below renders. The switch reloads the page, so it never changes in place. */
export default function LangBoundary({ lang, children }: { lang: Lang; children: ReactNode }) {
  setLang(lang);
  return <>{children}</>;
}
