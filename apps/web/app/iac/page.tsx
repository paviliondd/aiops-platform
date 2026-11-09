"use client";

import { useEffect, useState } from "react";
import { apiFetch, apiRequest, errorText } from "../../lib/auth";
import Gate from "../Gate";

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
type Source = Template & { files: Record<string, string> };
const providers = { aws: "AWS", azure: "Azure", gcp: "Google Cloud" };
const fields: Record<string, string> = {
  name: "Tên mạng", cidr: "Dải IP riêng (CIDR)", region: "AWS Region",
  location: "Azure Location", resource_group: "Resource Group hiện có", project: "Google Cloud Project ID",
};

function Catalog({ canExport }: { canExport: boolean }) {
  const [items, setItems] = useState<Template[] | null>(null);
  const [provider, setProvider] = useState<keyof typeof providers>("aws");
  const [choice, setChoice] = useState("");
  const [source, setSource] = useState<Source | null>(null);
  const [file, setFile] = useState("main.tf");
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const options = items?.filter((item) => item.provider === provider) ?? [];
  const slug = options.find((item) => item.slug === choice)?.slug ?? options[0]?.slug;

  useEffect(() => {
    let active = true;
    apiFetch("/api/iac/templates").then((r) => {
      if (!active) return;
      if (r.status === 200) setItems((r.body as { items: Template[] }).items);
      else setError(errorText(r.status, r.body));
    }).catch(() => { if (active) setError("Không tải được catalog."); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!slug) return;
    let active = true;
    setLoading(true);
    setError("");
    apiFetch(`/api/iac/templates/${provider}/${slug}`).then((r) => {
      if (!active) return;
      if (r.status !== 200) throw new Error(errorText(r.status, r.body));
      const selected = r.body as Source;
      setSource(selected);
      setValues(selected.parameters);
      setFile("main.tf");
    }).catch((e: unknown) => {
      if (active) setError(e instanceof Error ? e.message : "Không tải được template.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [provider, slug]);

  const selected = source?.provider === provider && source.slug === slug ? source : null;

  async function download() {
    if (!selected) return;
    setDownloading(true);
    setError("");
    try {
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
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không tải được file ZIP.");
    } finally {
      setDownloading(false);
    }
  }

  return <>
    <header className="ops-heading"><div>
      <div className="ops-eyebrow">CLOUD / INFRASTRUCTURE AS CODE</div>
      <h1>Thư viện Terraform</h1>
      <p>Chọn mẫu mạng riêng, xem mã nguồn và chuẩn bị gói cấu hình.</p>
    </div></header>
    <section className="ops-panel">
      <h2>Chọn template</h2>
      <div className="ops-filters">
        <label>Nhà cung cấp<select value={provider} disabled={downloading} onChange={(e) => {
          setChoice("");
          setProvider(e.target.value as keyof typeof providers);
        }}>{Object.entries(providers).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label>Template<select value={slug ?? ""} disabled={!options.length || downloading} onChange={(e) => setChoice(e.target.value)}>
          {options.map((item) => <option key={item.slug} value={item.slug}>{item.title} · v{item.version}</option>)}
        </select></label>
      </div>
      {(loading || (!items && !error)) && <p role="status">Đang tải template…</p>}
      {error && <p className="ops-callout" role="alert">{error}</p>}
    </section>
    {selected && !loading && <>
      <section className="ops-panel">
        <h2>{selected.title}</h2>
        <p>{selected.description}</p>
        <form onSubmit={(e) => { e.preventDefault(); void download(); }}>
          <div className="ops-filters">{Object.entries(values).map(([key, value]) =>
            <label key={key}>{fields[key] ?? key}<input required maxLength={64} value={value}
              disabled={!canExport || downloading} onChange={(e) => setValues({ ...values, [key]: e.target.value })} /></label>
          )}</div>
          {canExport && <button className="ops-button" disabled={downloading}>{downloading ? "Đang đóng gói…" : "Tải Terraform ZIP"}</button>}
        </form>
        <details><summary>Quyền cloud cần đối chiếu</summary><ul>
          {selected.permissions.map((permission) => <li key={permission}><code>{permission}</code></li>)}
        </ul></details>
      </section>
      <section className="ops-panel">
        <h2>Mã nguồn</h2>
        <div className="ops-tabs" role="group" aria-label="File Terraform">
          {Object.keys(selected.files).map((name) => <button key={name} type="button" aria-pressed={file === name} onClick={() => setFile(name)}>{name}</button>)}
        </div>
        <pre className="ops-code" style={{ overflowX: "auto" }}><code>{selected.files[file]}</code></pre>
        <p className="ops-subtle">Phiên bản {selected.version} · SHA-256 <code>{selected.digest.slice(0, 16)}</code></p>
      </section>
    </>}
  </>;
}

export default function Page() {
  return <main className="ops-workspace">
    <Gate min="viewer">{(me) => <Catalog canExport={me.role !== "viewer"} />}</Gate>
  </main>;
}
