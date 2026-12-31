"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { t } from "../lib/i18n";
import { Icon } from "./icons";
import type { Item } from "./Nav";

const plain = (text: string) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase();

/** Go to any page by typing part of its name, with or without accents. Opens with Ctrl K or Command K. */
export default function Jump({ items }: { items: Item[] }) {
  const dialog = useRef<HTMLDialogElement>(null), router = useRouter(), [text, setText] = useState(""), [at, setAt] = useState(0);
  const found = items.filter(i => plain(`${t(i.label)} ${i.label}`).includes(plain(text.trim())));
  const open = () => { setText(""); setAt(0); dialog.current?.showModal(); };
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (dialog.current?.open) dialog.current.close(); else open(); } };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const go = (item?: Item) => { if (item) { dialog.current?.close(); router.push(item.href); } };
  return <>
    <button type="button" className="jump-open" onClick={open}><Icon name="search" />{t("Go to page")}<kbd>Ctrl K</kbd></button>
    <dialog ref={dialog} className="jump" aria-label={t("Go to page")} onClick={e => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
      <input autoFocus role="combobox" aria-expanded="true" aria-controls="jump-list" aria-activedescendant={found[at] ? `jump-${at}` : undefined} aria-label={t("Page name")} placeholder={t("Page name")} value={text}
        onChange={e => { setText(e.target.value); setAt(0); }}
        onKeyDown={e => { const by = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (by) { e.preventDefault(); setAt(n => (n + by + found.length) % (found.length || 1)); } else if (e.key === "Enter") { e.preventDefault(); go(found[at]); } }} />
      <ul id="jump-list" role="listbox" aria-label={t("Pages")}>{found.map((item, i) => <li key={item.href} id={`jump-${i}`} role="option" aria-selected={i === at} onClick={() => go(item)} onMouseMove={() => setAt(i)}>{t(item.label)}</li>)}</ul>
      {!found.length && <p className="ops-subtle">{t("No page has that name.")}</p>}
    </dialog></>;
}
