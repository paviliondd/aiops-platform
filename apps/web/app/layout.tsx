import type { ReactNode } from "react";
import Nav from "./Nav";
import "./globals.css";

export const metadata = {
  title: "AIOps Platform",
  description: "K8s AIOps & Multi-Cloud ChatOps control panel",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="vi">
      <body>
        <Nav />
        <div id="main-content" tabIndex={-1}>{children}</div>
      </body>
    </html>
  );
}
