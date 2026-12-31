"use client";
import { useEffect, useRef, type ReactNode } from "react";
import { t } from "../lib/i18n";
import { Icon } from "./icons";

/** A form that slides over the page. The browser keeps the focus inside and closes it with Escape. */
export default function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = ref.current; if (dialog && !dialog.open) { dialog.showModal(); dialog.querySelector<HTMLElement>("form input:not([type=radio], [type=checkbox]), form select")?.focus(); } }, []);
  return <dialog ref={ref} className="sheet" aria-label={title} onClose={onClose}>
    <header><h2>{title}</h2><button type="button" className="icon-button" aria-label={t("Close")} onClick={() => ref.current?.close()}><Icon name="close" /></button></header>
    {children}
  </dialog>;
}
