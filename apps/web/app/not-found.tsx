"use client";
import { t } from "../lib/i18n";

export default function NotFound() {
  return <main className="ops-workspace"><section className="ops-panel ui-signin"><h1>{t("This page does not exist")}</h1>
    <p className="ops-copy">{t("The link may be old, or the address was typed wrong.")}</p><a className="ops-button" href="/now">{t("Go to the overview")}</a></section></main>;
}
