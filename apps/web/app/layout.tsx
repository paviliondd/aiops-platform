import type { ReactNode } from "react";
import { cookies } from "next/headers";
import Script from "next/script";
import { LANG_COOKIE, parseLang } from "../lib/i18n";
import LangBoundary from "./LangBoundary";
import Nav from "./Nav";
import "./globals.css";

export const metadata = {
  title: "AIOps",
  description: "Kubernetes incidents, error logs, diagnosis and approved changes",
};

export const viewport = { width: "device-width", initialScale: 1 };

export default async function RootLayout({ children }: { children: ReactNode }) {
  const lang = parseLang((await cookies()).get(LANG_COOKIE)?.value) ?? parseLang(process.env.AIOPS_DEFAULT_LANGUAGE) ?? "vi";
  return (
    <html lang={lang}>
      <body className="ops-app">
        <Script src="/runtime-config.js" strategy="beforeInteractive" />
        <LangBoundary lang={lang}>
          <Nav />
          <div id="main-content" tabIndex={-1}>{children}</div>
        </LangBoundary>
      </body>
    </html>
  );
}
