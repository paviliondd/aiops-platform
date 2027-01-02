import { t } from "./i18n";

/** Only the settings that this kind of connection has. The server refuses any other name. */
export const known = (fields: { name: string }[], values: Record<string, string>) =>
  Object.fromEntries(Object.entries(values).filter(([name]) => fields.some(f => f.name === name)));

/** What the AWS steps found out, under the names of the form. One kind asks for a list of regions, the other for one region. */
export const fromAws = (fields: { name: string }[], from: { account_id: string; region: string; role_arn: string; external_id: string; prefix: string }) =>
  known(fields, { ...from, regions: from.region });

/** Why a value was refused: the setting, and what it has to look like. */
export function invalidText(label: string, example: string, value: string): string {
  const needs = example.startsWith("https://") && /^http:/i.test(value.trim()) ? t("It must start with https://.") : example ? t("It has to look like this: {example}", { example }) : "";
  return `${t("“{field}” is not valid.", { field: label })} ${needs}`.trim();
}

export type Tested = { at: string; code: string; facts?: Record<string, string | number | string[] | number[]> };

/** Why the last test failed. What the API found out about the address is filled in, with Services that do exist when the name was wrong. */
export function testText({ code, facts = {} }: Tested): string {
  const text = t(`error:${code}`, Object.fromEntries(Object.entries(facts).map(([k, v]) => [k, Array.isArray(v) ? v.join(", ") : v])));
  return Array.isArray(facts.near) && facts.near.length ? `${text} ${t("Services AIOps can see: {names}.", { names: facts.near.join(", ") })}` : text;
}
