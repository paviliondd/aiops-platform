import type { ReactNode } from "react";
import Script from "next/script";
import Nav from "./Nav";
import "./globals.css";

export const metadata = {
  title: "AIOps Platform",
  description: "K8s AIOps & Multi-Cloud ChatOps control panel",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="ops-app">
        <Script src="/runtime-config.js" strategy="beforeInteractive" />
        <Nav />
        <div id="main-content" tabIndex={-1}>{children}</div>
      </body>
    </html>
  );
}
