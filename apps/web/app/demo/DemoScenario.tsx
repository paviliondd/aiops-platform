"use client";

import { t } from "../../lib/i18n";
import { useState } from "react";
import Gate from "../Gate";

const views = ["Timeline", "Evidence", "Verification"] as const;
type View = typeof views[number];

function Scenario() {
  const [view, setView] = useState<View>("Timeline");

  return <>
    <header className="ops-heading">
      <div>
        <h1>{t("Sample incident")}</h1>
        <p>{t("Practice investigating a Kubernetes startup failure with synthetic data.")}</p>
      </div>
      <a className="ops-link" href="/now">{t("Open live Overview ↗")}</a>
    </header>
    <section className="ops-panel" aria-labelledby="demo-workload">
      <div className="ops-eyebrow">{t("DEMO CLUSTER / SHOP")}</div>
      <h2 id="demo-workload">{t("checkout-api")}</h2>
      <div className="ops-chips"><span>{t("CrashLoopBackOff")}</span><span>{t("Deployment")}</span><span>{t("0 / 1 ready")}</span></div>
      <div className="ops-tabs ops-detail-tabs" role="group" aria-label={t("Sample incident views")}>
        {views.map(name => <button type="button" key={name} className={view === name ? "active" : ""}
          aria-pressed={view === name} onClick={() => setView(name)}>{t(name)}</button>)}
      </div>

      {view === "Timeline" && <ol className="explorer-timeline">
        <li><time className="ops-eyebrow">{t("09:12 UTC")}</time><h3>{t("Deployment revision 18 rolled out")}</h3><p className="ops-copy">{t("The new Pod started with the checkout configuration.")}</p></li>
        <li><time className="ops-eyebrow">{t("09:13 UTC")}</time><h3>{t("Container exited during startup")}</h3><p className="ops-copy">{t("Kubernetes reported CrashLoopBackOff as the restart policy retried the container.")}</p></li>
        <li><time className="ops-eyebrow">{t("09:14 UTC")}</time><h3>{t("Incident recorded")}</h3><p className="ops-copy">{t("The collector linked the failing Pod to checkout-api.")}</p></li>
      </ol>}

      {view === "Evidence" && <>
        <h3>{t("Previous container log")}</h3>
        <pre className="ops-code incident-rca-text">{t("startup failed: required setting CHECKOUT_REGION missing")}</pre>
        <h3>{t("Kubernetes event")}</h3>
        <p className="ops-copy">{t("Back-off restarting failed container checkout in Pod checkout-api-demo.")}</p>
        <h3>{t("What to check")}</h3>
        <p className="ops-copy">{t("Compare revisions 17 and 18 to see whether the Deployment lost its CHECKOUT_REGION reference. CPU and memory metrics are unavailable in this sample.")}</p>
      </>}

      {view === "Verification" && <>
        <h3>{t("Verify recovery after an approved fix")}</h3>
        <ol className="ops-steps">
          <li>{t("Check that rollout reports one ready replica.")}</li>
          <li>{t("Confirm that startup completes and the restart count stops increasing.")}</li>
          <li>{t("Check the checkout request success rate before marking the incident resolved.")}</li>
        </ol>
        <p className="ops-subtle">{t("This sample stops at verification. It sends no change requests to Kubernetes.")}</p>
      </>}
    </section>
  </>;
}

export default function DemoScenario() {
  return <main className="ops-workspace"><Gate min="viewer">{() => <Scenario />}</Gate></main>;
}
