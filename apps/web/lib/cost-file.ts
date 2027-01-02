/** Reads a cost export from any provider in the browser: finds the columns, or takes the ones a person chose, and turns each line into a CostRow. */
import { parseUnits, type CostRow } from "./finops";

export type Table = { header: string[]; rows: string[][]; delimiter: string };
export const FIELDS = ["date", "service", "amount", "currency", "account", "region", "team"] as const;
export type FieldName = typeof FIELDS[number];
export type Mapping = Record<FieldName, number>;  // column number, -1 when the file has none
export type Options = { currency: string; order: "" | "dmy" | "mdy" };
export type Converted = { rows: CostRow[]; skipped: number; rounded: number };

export const MAX_BYTES = 20_000_000, MAX_ROWS = 200_000;
export const REQUIRED: readonly FieldName[] = ["date", "service", "amount"];
/** Stands for a label the file does not have. Shown as a group of its own, never dropped. */
export const UNLABELED = "—";

// Names used by this page's own format, AWS Cost and Usage Reports, Azure exports, Google Cloud billing exports and FOCUS, without punctuation. The first match wins.
const NAMES: Record<FieldName, string[]> = {
  date: ["date", "lineitemusagestartdate", "usagestartdate", "usagestarttime", "chargeperiodstart", "usagedate", "usagedatetime", "billingperiodstart", "billbillingperiodstartdate", "day", "month", "invoicemonth", "ngay", "thang"],
  service: ["service", "servicename", "productproductname", "lineitemproductcode", "productcode", "productservicecode", "servicedescription", "metercategory", "consumedservice", "product", "dichvu"],
  amount: ["amount", "lineitemunblendedcost", "unblendedcost", "billedcost", "costinbillingcurrency", "pretaxcost", "cost", "effectivecost", "netcost", "total", "chiphi", "sotien"],
  currency: ["currency", "lineitemcurrencycode", "currencycode", "billingcurrency", "billingcurrencycode", "tiente"],
  account: ["account", "accountid", "accountname", "lineitemusageaccountname", "lineitemusageaccountid", "linkedaccount", "subaccountname", "subaccountid", "subscriptionname", "subscriptionid", "projectid", "projectname", "project", "taikhoan"],
  region: ["region", "regionid", "regionname", "productregioncode", "productregion", "resourcelocation", "locationregion", "location", "vung", "khuvuc"],
  team: ["team", "resourcetagsuserteam", "resourcetagsteam", "usertagteam", "tagsteam", "costcenter", "department", "nhom"],
};
const plain = (name: string) => name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase().replace(/[^a-z0-9]/g, "");

function records(raw: string, delimiter: string, limit = Infinity): string[][] {
  const out: string[][] = [], plainRun = new RegExp(`[${delimiter}"\\r\\n]`, "g");
  let row: string[] = [], value = "", quoted = false, closed = false;
  const end = () => { row.push(value); value = ""; closed = false; };
  const line = () => { end(); if (row.some(v => v.trim())) out.push(row); row = []; };
  for (let i = 0; i < raw.length && out.length < limit; i++) {
    const c = raw[i];
    if (quoted) {
      if (c !== '"') { const end = raw.indexOf('"', i), stop = end < 0 ? raw.length : end; value += raw.slice(i, stop); i = stop - 1; }
      else if (raw[i + 1] === '"') { value += '"'; i++; }
      else { quoted = false; closed = true; }
    } else if (c === delimiter) end();
    else if (c === "\n") line();
    else if (c === "\r") continue;
    else if (c === '"' && !closed && !value.trim()) { value = ""; quoted = true; }
    else if (closed) { if (c.trim()) throw new Error("Unexpected character after a closing quote."); }
    else { // the whole run of ordinary characters at once: a large file has millions of them
      plainRun.lastIndex = i + 1;
      const stop = plainRun.exec(raw)?.index ?? raw.length;
      value += raw.slice(i, stop); i = stop - 1;
    }
  }
  if (quoted) throw new Error("A quotation mark is never closed.");
  if (out.length < limit && (value || row.length)) line();
  return out;
}

export function readTable(raw: string): Table {
  if (raw.length > MAX_BYTES) throw new Error("The file must be no larger than 20 MB.");
  const text = raw.replace(/^\uFEFF/, ""), widest = (d: string) => { try { return records(text, d, 1)[0]?.length ?? 0; } catch { return 0; } };
  const delimiter = [",", ";", "\t"].sort((a, b) => widest(b) - widest(a))[0];
  const [header, ...rows] = records(text, delimiter);
  if (!header || header.length < 2 || !rows.length || rows.length > MAX_ROWS) throw new Error("The file must have a header, at least two columns and 1–200,000 records.");
  return { header: header.map(h => h.trim()), rows, delimiter };
}

export function guess(header: string[]): Mapping {
  const names = header.map(plain), taken = new Set<number>();
  return Object.fromEntries(FIELDS.map(field => {
    const at = NAMES[field].map(name => names.indexOf(name)).find(i => i >= 0 && !taken.has(i)) ?? -1;
    taken.add(at);
    return [field, at];
  })) as Mapping;
}

const SLASHED = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?:\D|$)/;

/** Whether 03/04/2026 is in March or April. "" when nothing in the file decides it, "iso" when no date is written that way. */
export function dateOrder(table: Table, column: number): "dmy" | "mdy" | "iso" | "" {
  let seen = false;
  for (const row of table.rows) {
    const found = SLASHED.exec((row[column] ?? "").trim());
    if (!found) continue;
    seen = true;
    if (Number(found[1]) > 12) return "dmy";
    if (Number(found[2]) > 12) return "mdy";
  }
  return seen ? "" : "iso";
}

function readDate(text: string, order: string): string | null {
  const iso = /^(\d{4})[-/]?(\d{2})(?:[-/]?(\d{2}))?(?:[T\s].*)?$/.exec(text), slashed = SLASHED.exec(text);
  if (slashed && !order) throw new Error("Choose whether the day or the month comes first in the dates.");
  const parts = iso ? [iso[1], iso[2], iso[3] ?? "01"] : slashed ? [slashed[3], slashed[order === "dmy" ? 2 : 1], slashed[order === "dmy" ? 1 : 2]] : null;
  if (!parts) return null;
  const date = `${parts[0]}-${parts[1].padStart(2, "0")}-${parts[2].padStart(2, "0")}`, at = new Date(date + "T00:00:00Z");
  return !isNaN(at.getTime()) && at.toISOString().slice(0, 10) === date ? date : null;
}

/** "1.234,56" or "1,234.56"? Decided once for the whole column, so one line cannot be read differently from the next. */
function decimalComma(table: Table, column: number): boolean {
  let threes = false;
  for (const row of table.rows) {
    const text = (row[column] ?? "").replace(/[^\d.,]/g, ""), comma = text.lastIndexOf(","), dot = text.lastIndexOf(".");
    if (comma < 0) { if (dot >= 0) return false; continue; }
    if (dot > comma) return false;
    if (dot >= 0 || text.length - comma !== 4) return text.indexOf(",") === comma;
    threes = true;
  }
  return threes && table.delimiter === ";";
}

/** Integer millionths. Providers write up to ten decimals, or 1.2E-7; those are rounded to six. */
function readAmount(text: string, comma: boolean): { units: number; rounded: boolean } | null {
  let clean = text.replace(/[\s\u00a0]/g, "").replace(/^([+-]?)(?:[A-Z]{3}|[$€£¥₫])/, "$1").replace(/(?:[A-Z]{3}|[$€£¥₫])$/, "");
  const paid = /^\((.+)\)$/.exec(clean);
  if (paid) clean = "-" + paid[1];
  clean = (comma ? clean.replace(/\./g, "").replace(",", ".") : clean.replace(/,(?=\d{3}(?:\D|$))/g, "")).replace(/^\+/, "");
  if (!/^-?(\d+\.?\d*|\.\d+)(e[+-]?\d{1,3})?$/i.test(clean)) return null;
  if (/e/i.test(clean)) { const n = Number(clean); if (!(Math.abs(n) < 1e10)) return null; clean = n.toFixed(12); }
  const negative = clean.startsWith("-"), [whole, fraction = ""] = clean.replace("-", "").split(".");
  if (whole.length > 10 && !/^0*\d{1,10}$/.test(whole)) return null;
  const units = parseUnits(`${negative ? "-" : ""}${Number(whole || 0)}.${fraction.padEnd(6, "0").slice(0, 6)}`);
  const up = Number(fraction[6] ?? 0) >= 5 ? (negative ? -1 : 1) : 0;
  return { units: units + up || 0, rounded: /[1-9]/.test(fraction.slice(6)) };
}

const bad = (text: string) => text.length > 200 || /[\x00-\x1f\x7f]/.test(text);

/** Every line becomes a CostRow or stops the import with its number. Only lines without a date, usually totals, are left out, and they are counted. */
export function convert(table: Table, mapping: Mapping, options: Options, limit = Infinity): Converted {
  for (const field of REQUIRED) if (mapping[field] < 0) throw new Error("Choose the columns for the date, the service and the amount.");
  if (mapping.currency < 0 && !/^[A-Z]{3}$/.test(options.currency)) throw new Error("Choose the currency column, or type the currency, for example USD.");
  const found = dateOrder(table, mapping.date), order = found === "iso" ? "" : found || options.order, comma = decimalComma(table, mapping.amount);
  const rows: CostRow[] = [], dates = new Map<string, string | null>();  // a month has few different dates
  let skipped = 0, rounded = 0;
  for (const [index, values] of table.rows.slice(0, limit).entries()) {
    const at = (field: FieldName) => mapping[field] < 0 ? "" : (values[mapping[field]] ?? "").trim(), fail = (why: string) => new Error(`Record ${index + 1}: ${why}`);
    if (values.length > table.header.length) throw fail("more values than columns.");
    if (!at("date")) { skipped++; continue; }
    const written = at("date"), date = dates.has(written) ? dates.get(written) : readDate(written, order);
    if (!dates.has(written)) dates.set(written, date ?? null);
    if (!date) throw fail("invalid date.");
    const amount = readAmount(at("amount"), comma);
    if (!amount) throw fail("invalid amount.");
    const currency = mapping.currency < 0 ? options.currency : at("currency").toUpperCase();
    if (!/^[A-Z]{3}$/.test(currency)) throw fail("invalid currency.");
    const [service, account, region, team] = (["service", "account", "region", "team"] as const).map(f => at(f) || UNLABELED);
    if ([service, account, region, team].some(bad)) throw fail("a label is too long or has control characters.");
    if (amount.rounded) rounded++;
    rows.push({ date, account, region, service, team, currency, units: amount.units });
  }
  if (!rows.length) throw new Error("No line of this file has a date.");
  return { rows, skipped, rounded };
}
