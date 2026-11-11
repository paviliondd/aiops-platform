"use client";

import { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { apiFetch, apiRequest, errorText } from "../../lib/auth";
import Gate from "../Gate";

const DraftEditor = dynamic(() => import("./DraftEditor"), {
  ssr: false,
  loading: () => <p role="status" className="iac-editor">Đang tải trình sửa mã…</p>,
});

type Template = {
  provider: string;
  slug: string;
  title: string;
  description: string;
  version: string;
  digest: string;
  parameters: Record<string, string>;
  permissions: string[];
};
type Source = Template & {
  engine?: "terraform" | "cloudformation";
  generated?: boolean;
  files: Record<string, string>;
};
type GeneratedBundle = Source & {
  engine: "terraform" | "cloudformation";
  resource_types: string[];
  scoped_role: Record<string, unknown>;
  scan_report: {
    passed: boolean;
    checkov_passed_checks: number;
    checkov_failed_checks: number;
    findings: string[];
  };
  cost_estimate: {
    monthly_usd: string;
    within_budget: boolean;
    breakdown: { resource_type: string; monthly_usd: string }[];
  };
  rounds_used: number;
};

const providers = { aws: "AWS", azure: "Azure", gcp: "Google Cloud" };
const engines = {
  terraform: "Terraform (HCL - Multi-Cloud)",
  cloudformation: "AWS CloudFormation (YAML/JSON)",
};
const fields: Record<string, string> = {
  name: "Tên Stack / Mạng",
  cidr: "Dải IP riêng (CIDR)",
  region: "AWS Region",
  location: "Azure Location",
  resource_group: "Resource Group hiện có",
  project: "Google Cloud Project ID",
};

function Catalog({ canExport }: { canExport: boolean }) {
  const [items, setItems] = useState<Template[] | null>(null);
  const [provider, setProvider] = useState<keyof typeof providers>("aws");
  const [engine, setEngine] = useState<keyof typeof engines>("terraform");
  const [choice, setChoice] = useState("");
  const [source, setSource] = useState<Source | null>(null);
  const [file, setFile] = useState("main.tf");
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [request, setRequest] = useState("");
  const [lastRequest, setLastRequest] = useState("");
  const [drafts, setDrafts] = useState<Record<string, Record<string, string>>>({});
  const [generating, setGenerating] = useState(false);
  const [suggestionStatus, setSuggestionStatus] = useState("");
  const [roleDoc, setRoleDoc] = useState<Record<string, unknown> | null>(null);
  const [roleLoading, setRoleLoading] = useState(false);
  const [roleError, setRoleError] = useState("");
  const [estimateDoc, setEstimateDoc] = useState<{
    monthly_usd: string;
    within_budget: boolean;
    breakdown: { resource_type: string; monthly_usd: string }[];
  } | null>(null);
  const [validateDoc, setValidateDoc] = useState<{ passed: boolean; rounds_used: number; checks?: number } | null>(null);
  const [checkLoading, setCheckLoading] = useState(false);
  const skipCatalogLoad = useRef(false);

  const options = items?.filter((item) => item.provider === provider) ?? [];
  const slug = options.find((item) => item.slug === choice)?.slug ?? options[0]?.slug;

  useEffect(() => {
    let active = true;
    apiFetch("/api/iac/templates")
      .then((r) => {
        if (!active) return;
        if (r.status === 200) setItems((r.body as { items: Template[] }).items);
        else setError(errorText(r.status, r.body));
      })
      .catch(() => {
        if (active) setError("Không tải được catalog.");
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!slug) return;
    if (skipCatalogLoad.current) {
      skipCatalogLoad.current = false;
      return;
    }
    let active = true;
    setLoading(true);
    setError("");
    setRoleDoc(null);
    setRoleError("");
    setEstimateDoc(null);
    setValidateDoc(null);
    apiFetch(`/api/iac/templates/${provider}/${slug}`)
      .then((r) => {
        if (!active) return;
        if (r.status !== 200) throw new Error(errorText(r.status, r.body));
        const selected = r.body as Source;
        setSource({ ...selected, engine: "terraform", generated: false });
        setValues(selected.parameters);
        setFile("main.tf");
      })
      .catch((e: unknown) => {
        if (active) setError(e instanceof Error ? e.message : "Không tải được template.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [provider, slug]);

  const selected = source;
  const draft = selected ? drafts[selected.digest] : undefined;
  const hasDraft = !!draft && Object.keys(draft).length > 0;

  function saveDraft(value: string) {
    if (!selected) return;
    setDrafts((current) => {
      const files = { ...current[selected.digest] };
      if (value === selected.files[file]) delete files[file];
      else files[file] = value;
      return { ...current, [selected.digest]: files };
    });
  }

  async function generateFromRequirement() {
    setLastRequest(request.trim());
    setGenerating(true);
    setSuggestionStatus("");
    setError("");
    setRoleError("");
    try {
      const targetProvider = engine === "cloudformation" ? "aws" : provider;
      if (engine === "cloudformation" && provider !== "aws") {
        setProvider("aws");
      }
      const result = await apiFetch("/api/iac/generate", "POST", {
        request: request.trim(),
        provider: targetProvider,
        engine,
      });
      if (result.status !== 200) throw new Error(errorText(result.status, result.body));
      const gen = result.body as GeneratedBundle;
      skipCatalogLoad.current = true;
      setSource({
        provider: gen.provider,
        slug: gen.slug,
        title: gen.title,
        description: gen.description,
        version: gen.version,
        digest: gen.digest,
        parameters: gen.parameters,
        permissions: gen.permissions,
        files: gen.files,
        engine: gen.engine,
        generated: true,
      });
      setValues(gen.parameters);
      const firstFile = gen.engine === "cloudformation" ? "template.yaml" : "main.tf";
      setFile(firstFile);
      setEstimateDoc(gen.cost_estimate);
      setValidateDoc({
        passed: gen.scan_report.passed,
        rounds_used: gen.rounds_used,
        checks: gen.scan_report.checkov_passed_checks,
      });
      setRoleDoc(gen.scoped_role);
      setSuggestionStatus(
        `Đã tự động sinh ${Object.keys(gen.files).length} file ${
          gen.engine === "cloudformation" ? "AWS CloudFormation (YAML)" : "Terraform (HCL)"
        } trực tiếp từ yêu cầu và vượt qua ${gen.scan_report.checkov_passed_checks} kiểm tra bảo mật Checkov/OPA.`
      );
    } catch (e) {
      setSuggestionStatus(e instanceof Error ? e.message : "Không thể sinh mã IaC từ yêu cầu.");
    } finally {
      setGenerating(false);
    }
  }

  async function download() {
    if (!selected) return;
    setDownloading(true);
    setError("");
    try {
      if (selected.generated || hasDraft) {
        const mergedFiles = { ...selected.files, ...(draft ?? {}) };
        const activeEngine = selected.engine ?? "terraform";
        const response = await apiRequest("/api/iac/generate/export", "POST", {
          provider: selected.provider,
          engine: activeEngine,
          slug: selected.slug,
          files: mergedFiles,
        });
        if (!response.ok) throw new Error(errorText(response.status, await response.json()));
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = `${selected.provider}-${activeEngine}-${selected.slug}.zip`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else {
        const response = await apiRequest(`/api/iac/templates/${provider}/${selected.slug}/export`, "POST", {
          digest: selected.digest,
          parameters: values,
        });
        if (!response.ok) throw new Error(errorText(response.status, await response.json()));
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = `${provider}-${selected.slug}-${selected.version}.zip`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không tải được file ZIP.");
    } finally {
      setDownloading(false);
    }
  }

  async function previewRole() {
    if (!selected) return;
    if (selected.generated && roleDoc) return;
    setRoleLoading(true);
    setRoleError("");
    setRoleDoc(null);
    try {
      const payload: Record<string, string> = {
        tenant: "aiops",
        environment: "dev",
        project: values.project ?? values.resource_group ?? "network",
        name: values.name ?? "aiops-private",
      };
      if (provider === "aws") {
        payload.account = "111122223333";
        payload.region = values.region ?? "ap-southeast-1";
      } else if (provider === "azure") {
        payload.subscription_id = "00000000-1111-2222-3333-444444444444";
        payload.resource_group = values.resource_group ?? "aiops-sandbox";
      } else {
        payload.project_id = values.project ?? "aiops-sandbox";
      }
      const res = await apiFetch(`/api/iac/templates/${provider}/${selected.slug}/role`, "POST", payload);
      if (res.status !== 200) throw new Error(errorText(res.status, res.body));
      setRoleDoc(res.body as Record<string, unknown>);
    } catch (e) {
      setRoleError(e instanceof Error ? e.message : "Không tạo được chính sách IAM theo mẫu.");
    } finally {
      setRoleLoading(false);
    }
  }

  async function runCostAndValidate() {
    if (!selected) return;
    if (selected.generated) return;
    setCheckLoading(true);
    setRoleError("");
    try {
      const est = await apiFetch(`/api/iac/templates/${provider}/${selected.slug}/estimate`, "POST", {
        budget_usd: "500.00",
      });
      if (est.status === 200) {
        setEstimateDoc(
          est.body as {
            monthly_usd: string;
            within_budget: boolean;
            breakdown: { resource_type: string; monthly_usd: string }[];
          }
        );
      }
      if (canExport) {
        const val = await apiFetch(`/api/iac/templates/${provider}/${selected.slug}/validate-loop`, "POST", {
          parameters: values,
          max_rounds: 3,
        });
        if (val.status === 200) {
          setValidateDoc(val.body as { passed: boolean; rounds_used: number });
        }
      }
    } catch (e) {
      setRoleError(e instanceof Error ? e.message : "Không chạy được kiểm định chi phí & bảo mật.");
    } finally {
      setCheckLoading(false);
    }
  }

  const assistant = canExport && (
    <section className="ops-panel">
      <h2>Trình Sinh Mã Tự Động Terraform &amp; CloudFormation</h2>
      <p className="ops-copy">
        Nhập yêu cầu hạ tầng bằng ngôn ngữ tự nhiên — hệ thống sẽ tự động tổng hợp các file{" "}
        <code>main.tf</code> / <code>variables.tf</code> / <code>outputs.tf</code> (Terraform) hoặc{" "}
        <code>template.yaml</code> / <code>parameters.json</code> (AWS CloudFormation), quét bảo mật Checkov/cfn-nag +
        OPA và ước tính chi phí Infracost.
      </p>
      {lastRequest && <p className="iac-chat-request">{lastRequest}</p>}
      {suggestionStatus && (
        <p role="status" className="ops-callout">
          {suggestionStatus}
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void generateFromRequirement();
        }}
      >
        <div className="ops-filters" style={{ marginBottom: "0.75rem" }}>
          <label>
            Công cụ IaC (Engine)
            <select
              value={engine}
              disabled={generating || downloading}
              onChange={(e) => {
                const nextEngine = e.target.value as keyof typeof engines;
                setEngine(nextEngine);
                if (nextEngine === "cloudformation") setProvider("aws");
              }}
            >
              {Object.entries(engines).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Cloud Provider
            <select
              value={engine === "cloudformation" ? "aws" : provider}
              disabled={generating || downloading || engine === "cloudformation"}
              onChange={(e) => setProvider(e.target.value as keyof typeof providers)}
            >
              {Object.entries(providers).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="iac-chat-input">
          <label>
            Yêu cầu hạ tầng cần tự động sinh file
            <textarea
              value={request}
              maxLength={2000}
              required
              disabled={generating}
              rows={3}
              placeholder="Ví dụ: Tạo stack tên payment-prod CIDR 10.60.0.0/16 tại ap-southeast-1 gồm VPC riêng, EC2 t3.medium, RDS PostgreSQL Multi-AZ mã hóa và S3 bucket lưu trữ"
              onChange={(e) => setRequest(e.target.value)}
            />
          </label>
          <button className="ops-button" disabled={generating || !request.trim()}>
            {generating
              ? "Đang tự động sinh file IaC…"
              : engine === "cloudformation"
              ? "Tự động sinh CloudFormation YAML"
              : "Tự động sinh Terraform HCL"}
          </button>
        </div>
      </form>
    </section>
  );

  return (
    <>
      <header className="ops-heading">
        <div>
          <div className="ops-eyebrow">CLOUD / INFRASTRUCTURE AS CODE (TERRAFORM &amp; CLOUDFORMATION)</div>
          <h1>Trình Sinh Mã &amp; Thư viện Terraform / CloudFormation</h1>
          <p>
            Tự động sinh file Terraform HCL hoặc AWS CloudFormation YAML theo yêu cầu thực tế, kiểm định bảo mật
            Checkov/OPA, dự phóng chi phí Infracost và xuất gói triển khai.
          </p>
        </div>
      </header>
      <section className="ops-panel">
        <h2>Hoặc chọn mẫu chuẩn từ Catalog</h2>
        <div className="ops-filters">
          <label>
            Nhà cung cấp
            <select
              value={provider}
              disabled={downloading}
              onChange={(e) => {
                setChoice("");
                setProvider(e.target.value as keyof typeof providers);
              }}
            >
              {Object.entries(providers).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Template cơ sở
            <select
              value={slug ?? ""}
              disabled={!options.length || downloading}
              onChange={(e) => setChoice(e.target.value)}
            >
              {options.map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.title} · v{item.version}
                </option>
              ))}
            </select>
          </label>
        </div>
        {(loading || (!items && !error)) && <p role="status">Đang tải template…</p>}
        {error && (
          <p className="ops-callout" role="alert">
            {error}
          </p>
        )}
      </section>
      {selected && !loading && (
        <>
          <section className="ops-panel">
            <h2>
              {selected.title}{" "}
              {selected.generated && (
                <span className="ops-badge">
                  Đã tự động sinh ({selected.engine === "cloudformation" ? "CloudFormation" : "Terraform"})
                </span>
              )}
            </h2>
            <p>{selected.description}</p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void download();
              }}
            >
              <div className="ops-filters">
                {Object.entries(values).map(([key, value]) => (
                  <label key={key}>
                    {fields[key] ?? key}
                    <input
                      required
                      maxLength={64}
                      value={value}
                      disabled={!canExport || downloading}
                      onChange={(e) => setValues({ ...values, [key]: e.target.value })}
                    />
                  </label>
                ))}
              </div>
              {canExport && (
                <button className="ops-button" disabled={downloading}>
                  {downloading
                    ? "Đang kiểm định & đóng gói…"
                    : selected.engine === "cloudformation"
                    ? "Tải gói CloudFormation ZIP"
                    : "Tải gói Terraform ZIP"}
                </button>
              )}
            </form>
            <details open={!!selected.generated}>
              <summary>Quyền Cloud Least-Privilege, Dự phóng Chi phí &amp; Quét Bảo mật</summary>
              <ul>
                {selected.permissions.map((permission) => (
                  <li key={permission}>
                    <code>{permission}</code>
                  </li>
                ))}
              </ul>
              {canExport && !selected.generated && (
                <div style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="ops-button"
                    disabled={roleLoading}
                    onClick={() => void previewRole()}
                  >
                    {roleLoading ? "Đang tạo role…" : "Tạo Scoped IAM Role (Least-Privilege)"}
                  </button>
                  <button
                    type="button"
                    className="ops-button"
                    disabled={checkLoading}
                    onClick={() => void runCostAndValidate()}
                  >
                    {checkLoading ? "Đang kiểm định…" : "Dự phóng Chi phí (Infracost) & Quét Bảo mật"}
                  </button>
                </div>
              )}
              {roleError && (
                <p className="ops-callout" role="alert">
                  {roleError}
                </p>
              )}
              {estimateDoc && (
                <div className="ops-callout" style={{ marginTop: "0.5rem" }}>
                  <strong>Dự phóng Infracost: ${estimateDoc.monthly_usd}/tháng</strong> (
                  {estimateDoc.within_budget ? "Trong ngân sách OPA" : "Vượt ngân sách"})
                  {validateDoc && (
                    <span>
                      {" "}
                      · Quét Bảo mật (Checkov / cfn-nag + OPA):{" "}
                      <strong>
                        {validateDoc.passed
                          ? `PASS (${validateDoc.checks ?? validateDoc.rounds_used} checks)`
                          : "FAIL"}
                      </strong>
                    </span>
                  )}
                </div>
              )}
              {roleDoc && (
                <pre className="ops-code" style={{ marginTop: "0.5rem", overflowX: "auto" }}>
                  {JSON.stringify(roleDoc, null, 2)}
                </pre>
              )}
            </details>
          </section>
        </>
      )}
      <div className={canExport && selected && !loading ? "iac-workbench" : undefined}>
        {assistant}
        {selected && !loading && (
          <section className="ops-panel">
            <h2>
              Mã nguồn ({selected.engine === "cloudformation" ? "AWS CloudFormation YAML/JSON" : "Terraform HCL"})
            </h2>
            <div className="ops-tabs" role="group" aria-label="File IaC">
              {Object.keys(selected.files).map((name) => (
                <button key={name} type="button" aria-pressed={file === name} onClick={() => setFile(name)}>
                  {name}
                </button>
              ))}
            </div>
            <DraftEditor
              key={`${selected.digest}-${file}`}
              filename={file}
              readOnly={!canExport}
              value={draft?.[file] ?? selected.files[file]}
              onChange={saveDraft}
            />
            {canExport && (
              <p className="ops-subtle">
                Mọi chỉnh sửa trên Monaco Editor đều được máy chủ quét lại bảo mật (Checkov/cfn-nag + OPA + cấm skip
                comment) trước khi xuất gói ZIP.
              </p>
            )}
            {draft?.[file] !== undefined && (
              <button type="button" className="ops-button" onClick={() => saveDraft(selected.files[file])}>
                Khôi phục tệp gốc
              </button>
            )}
            <p className="ops-subtle">
              Phiên bản {selected.version} · SHA-256 <code>{selected.digest.slice(0, 16)}</code>
            </p>
          </section>
        )}
      </div>
    </>
  );
}

export default function Page() {
  return (
    <main className="ops-workspace">
      <Gate min="viewer">{(me) => <Catalog canExport={me.role !== "viewer"} />}</Gate>
    </main>
  );
}
