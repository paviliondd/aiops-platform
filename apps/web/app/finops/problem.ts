import { t } from "../../lib/i18n";

/** The reader of the file reports in English sentences that are also the keys of the translation. */
export function problem(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e), row = /^Record (\d+): (.+)$/.exec(text);
  return row ? t("Row {n}: {problem}", { n: row[1], problem: t(row[2]) }) : t(text);
}
