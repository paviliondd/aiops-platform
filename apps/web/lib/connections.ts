/** Only the settings that this kind of connection has. The server refuses any other name. */
export const known = (fields: { name: string }[], values: Record<string, string>) =>
  Object.fromEntries(Object.entries(values).filter(([name]) => fields.some(f => f.name === name)));

/** What the AWS steps found out, under the names of the form. One kind asks for a list of regions, the other for one region. */
export const fromAws = (fields: { name: string }[], from: { account_id: string; region: string; role_arn: string; external_id: string; prefix: string }) =>
  known(fields, { ...from, regions: from.region });
