"use client";
import { useMemo, useState } from "react";
import { convert, dateOrder, FIELDS, REQUIRED, type Converted, type Mapping, type Options, type Table } from "../../lib/cost-file";
import { displayCost } from "../../lib/finops";
import { t } from "../../lib/i18n";
import { problem } from "./problem";

const SAMPLE = 5;

/** Which column is which. Opens by itself when the file leaves something open, and shows how the first lines will be read. */
export default function Columns({ table, start, options, onRead, onCancel }: { table: Table; start: Mapping; options: Options; onRead: (read: Converted, mapping: Mapping, options: Options) => void; onCancel?: () => void }) {
  const [mapping, setMapping] = useState(start), [chosen, setChosen] = useState(options), [error, setError] = useState("");
  const order = mapping.date < 0 ? "iso" : dateOrder(table, mapping.date);
  const preview = useMemo(() => { try { return { rows: convert(table, mapping, chosen, SAMPLE).rows, error: "" }; } catch (e) { return { rows: [], error: problem(e) }; } }, [table, mapping, chosen]);
  function read() { try { onRead(convert(table, mapping, chosen), mapping, chosen); } catch (e) { setError(problem(e)); } }
  return <form className="ui-form cost-columns" onSubmit={e => { e.preventDefault(); read(); }}>
    <h3>{t("Which column is which?")}</h3>
    <p className="ops-subtle">{t("Date, service and amount are needed. Leave the others empty when the file does not have them.")}</p>
    <div className="cost-fields">{FIELDS.map(f => <label key={f}>{t(`cost-field:${f}`)}
      <select value={mapping[f]} required={REQUIRED.includes(f)} onChange={e => { setError(""); setMapping({ ...mapping, [f]: Number(e.target.value) }); }}>
        <option value={-1}>{t("Not in the file")}</option>{table.header.map((name, i) => <option key={i} value={i}>{name || t("Column {n}", { n: i + 1 })}</option>)}</select></label>)}
      {mapping.currency < 0 && <label>{t("Currency of all amounts")}<input required maxLength={3} pattern="[A-Za-z]{3}" placeholder="USD" value={chosen.currency} onChange={e => { setError(""); setChosen({ ...chosen, currency: e.target.value.toUpperCase() }); }} /></label>}
      {order === "" && <label>{t("Order in the dates")}<select required value={chosen.order} onChange={e => { setError(""); setChosen({ ...chosen, order: e.target.value as Options["order"] }); }}>
        <option value="">{t("Choose one")}</option><option value="dmy">{t("Day, month, year")}</option><option value="mdy">{t("Month, day, year")}</option></select></label>}</div>
    {preview.rows.length > 0 ? <div className="ui-table"><table><caption>{t("The first lines will be read like this")}</caption><thead><tr>{FIELDS.filter(f => f !== "currency").map(f => <th key={f}>{t(`cost-field:${f}`)}</th>)}</tr></thead>
      <tbody>{preview.rows.map((r, i) => <tr key={i}><td>{r.date}</td><td>{r.service}</td><td>{displayCost(r.units, r.currency)}</td><td>{r.account}</td><td>{r.region}</td><td>{r.team}</td></tr>)}</tbody></table></div>
      : <p className="ops-subtle">{preview.error}</p>}
    {error && <p role="alert" className="ops-callout">{error}</p>}
    <div className="ui-actions"><button className="ops-button">{t("Read the file")}</button>{onCancel && <button type="button" className="ui-button" onClick={onCancel}>{t("Cancel")}</button>}</div>
  </form>;
}
