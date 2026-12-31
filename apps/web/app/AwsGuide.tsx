"use client";
import { useState } from "react";
import { postJson } from "../lib/auth";
import { t } from "../lib/i18n";
import Copy from "./Copy";
import { ErrorNote, useRun } from "./shared";

type Guide = { role_name: string; role_arn: string; user: string | null; trust: object; permissions: object; assume: object | null; boundary: object | null; boundary_arn: string; commands: string };
export type AwsFilled = { account_id: string; region: string; role_arn: string; external_id: string; prefix: string };
export const secret = (length = 32) => { const set = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"; return Array.from(crypto.getRandomValues(new Uint32Array(length)), n => set[n % set.length]).join(""); };
const json = (value: object) => JSON.stringify(value, null, 2);

/** Writes the AWS policies with the reader's own account number in them, and says where each one goes. */
export default function AwsGuide({ purpose, onDone }: { purpose: "read" | "deploy"; onDone?: (filled: AwsFilled) => void }) {
  const [v, setV] = useState({ account_id: "", region: "ap-southeast-1", external_id: "", prefix: "tf", method: "access_key", issuer: "" }), [guide, setGuide] = useState<Guide | null>(null), { busy, error, run } = useRun();
  const set = (name: string) => (e: { target: { value: string } }) => { setV({ ...v, [name]: e.target.value.trim() }); setGuide(null); };
  const make = () => run("make", async () => {
    const external_id = v.method === "web_identity" ? "" : v.external_id || secret(24);
    setGuide(await postJson<Guide>("/api/aws/setup", { purpose, method: v.method, account_id: v.account_id, region: v.region, external_id, prefix: v.prefix, issuer: v.method === "web_identity" ? v.issuer.replace(/^https:\/\//, "") : "" }));
    setV({ ...v, external_id });
  });
  return <div className="aws-guide">
    <form className="ui-form" onSubmit={e => { e.preventDefault(); void make(); }}>
      <div className="ui-pair"><label>{t("AWS account number")}<input required inputMode="numeric" pattern="\d{12}" maxLength={12} placeholder="111122223333" value={v.account_id} onChange={set("account_id")} /><small>{t("12 digits, shown at the top right of the AWS console.")}</small></label>
        <label>{t("Region")}<input required pattern="[a-z]{2}(-[a-z]+)+-\d" value={v.region} onChange={set("region")} /></label></div>
      {purpose === "read" && <label>{t("How AIOps signs in")}<select value={v.method} onChange={set("method")}><option value="access_key">{t("With an access key")}</option><option value="web_identity">{t("With the cluster's identity, no key (EKS)")}</option></select></label>}
      {v.method === "web_identity" && <label>{t("OIDC issuer of the cluster")}<input required placeholder="oidc.eks.ap-southeast-1.amazonaws.com/id/…" value={v.issuer} onChange={set("issuer")} /></label>}
      {purpose === "deploy" && <label>{t("Names start with")}<input required pattern="[a-z][a-z0-9\-]{0,14}[a-z0-9]" value={v.prefix} onChange={set("prefix")} /><small>{t("AIOps may only manage roles and buckets whose name starts with this.")}</small></label>}
      <ErrorNote text={error} /><button className="ops-button" disabled={!!busy}>{guide ? t("Write it again") : t("Write the policies")}</button>
    </form>
    {guide && <>
      <ol className="steps">
        {guide.user && guide.assume && <li><h3>{t("Create the user {name}", { name: guide.user })}</h3><p>{t("IAM, Users, Create user. No console access. Then open it: Add permissions, Create inline policy, JSON, and paste this:")}</p>
          <Copy title={t("Policy of the user: it may only use the role")} text={json(guide.assume)} /></li>}
        {guide.boundary && <li><h3>{t("Create the policy {name}", { name: "aiops-boundary" })}</h3><p>{t("IAM, Policies, Create policy, JSON. It is the upper limit for every role that Terraform creates.")}</p><Copy title="aiops-boundary" text={json(guide.boundary)} /></li>}
        <li><h3>{t("Create the policy {name}", { name: guide.role_name })}</h3><p>{t("IAM, Policies, Create policy, JSON. It says what the role may do.")}</p><Copy title={t("Permissions policy: what the role may do")} text={json(guide.permissions)} /></li>
        <li><h3>{t("Create the role {name}", { name: guide.role_name })}</h3><p>{t("IAM, Roles, Create role, Custom trust policy. Paste only this document there. It says who may use the role.")}</p>
          <Copy title={t("Trust policy: who may use the role")} text={json(guide.trust)}><p className="ui-notes">{t("If AWS says \"Missing Principal\" or \"Unsupported Resource\", the permissions policy was pasted here by mistake. A trust policy has a Principal and never a Resource.")}</p></Copy>
          <p>{t("On the next page, tick the policy {name} from the step before, and finish.", { name: guide.role_name })}</p></li>
        {guide.user && <li><h3>{t("Create the access key")}</h3><p>{t("IAM, Users, {name}, Security credentials, Create access key, \"Application running outside AWS\". AWS shows the secret once, so enter it in AIOps right away.", { name: guide.user })}</p></li>}
      </ol>
      <details><summary>{t("Do all of this with one script instead (CloudShell or AWS CLI)")}</summary><Copy title={t("Script")} text={guide.commands} /></details>
      {onDone && <button type="button" className="ops-button" onClick={() => onDone({ account_id: v.account_id, region: v.region, role_arn: guide.role_arn, external_id: v.external_id, prefix: v.prefix })}>{t("Done in AWS, enter the key")}</button>}
    </>}
  </div>;
}
