# Validation — 2026-11-07

- `npm ci --prefix apps/web`: completed using existing lockfile.
- `npm run build --prefix apps/web`: passed compile, TypeScript and page generation; /workspace added.
- Browser desktop: sample incident selection updates evidence; search reduces queue to matching service; AI analysis tab displays the selected diagnostic proposal.
- Screenshot: images/workspace-preview.png.
- Mobile visual QA, full accessibility audit and other preview sections' interactions remain unverified.
- `npm audit --prefix apps/web --json`: 2 affected package entries, next (moderate, transitive PostCSS) and postcss (high). Automated recommended remediation changes major Next version; not applied. Assess compatible patch/override versus a deliberate framework migration before deployment.
- No backend or guardrail behavior changed; existing backend tests not rerun in this design increment. No real integrations, model calls, external writes or deployments were performed.
- No Git metadata present in workspace; no commit created.

Local preview: `cd apps/web && npm run dev`, then open http://localhost:3000/workspace .

## Bổ sung sau phiên triển khai

Trạng thái phần preview phía trên là lịch sử. Xem [report GĐ1–2](REPORT-GIAI-DOAN-1-2.md) và [validation summary](validation/phase-1-2/summary.json) cho backend/cluster/SSO/sandbox thật và dependency audit mới.
